"""Genie uses a real Streamable HTTP MCP client, including for local inference."""

import asyncio
import json
import os
import re

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
from pydantic import BaseModel, Field

import context
import nlu
import planner
import rules
import store
from account import Account
from domain import Payment, PolicyError, Result

MCP_URL = os.getenv("MCP_URL") or f"http://127.0.0.1:{os.getenv('PORT', '8000')}/mcp"


class Rejected(Exception):
    """A tool refused. The message is safe to show."""


class Exchange(BaseModel):
    question: str = Field(max_length=800)
    answer: str = Field(max_length=1200)


class Turn(BaseModel):
    context: list[Exchange] = Field(default_factory=list, max_length=3)
    text: str = Field(min_length=1, max_length=800)
    confirmation_id: str = ""
    previous: str = Field(default="", max_length=800)
    look: bool = False  # The user asked for ideas only. It can restrict, never permit.
    patient: bool = False  # Evaluation: wait for quota and never use the backup.
    pending: rules.Pending | None = None
    payment: Payment = "cod"
    offers: list[rules.Offer] = Field(default_factory=list, max_length=8)


async def handle(turn, call, usage, session, account, state):
    """Decide who answers. Order matters: meaning first, then commands, then the model.

    1. Facts about people are saved before anything else can touch a cart.
    2. Negated instructions are dropped. Questions are answered without writing.
    3. Who, where and which cart are settled (see context.py).
    4. Fixed commands and clear edits are deterministic, so a model never handles approval.
    """
    setting = context.Setting(turn, call, account)
    try:
        reply = await setting.settle()
        if not reply:
            p = account.eater()
            talk = state["talk"] = rules.Conversation(
                turn, p, call, account, setting.fixed
            )
            if not nlu.question(turn.text):
                talk.keep_exclusions()
            reply = setting.command and await setting.command(talk)
            reply = reply or await respond(talk, nlu.intent(turn.text), usage, session)
            if talk.left_out and (reply.cards or reply.result or "No match" in reply.text):  # fmt: skip
                remind(reply, talk)
    except (Rejected, PolicyError) as e:
        reply = rules.Reply(text=str(e))
    if setting.notes:
        note = " ".join(setting.notes)
        reply.text = note + "\n" + reply.text
        reply.lead = reply.lead and note + "\n" + reply.lead
    return reply


def remind(reply, talk):
    """Mention a remembered allergy when it changed what this request could find."""
    count = sum(talk.left_out.values())
    what = " and ".join(k.replace("_", " ") for k in sorted(talk.left_out))
    whose = rules.names(talk.people)
    dishes = "1 dish that lists" if count == 1 else f"{count} dishes that list"
    reply.notice = (
        f"I remember the {what} allergy for {whose}, so I left out {dishes} it."
    )
    if not talk.people:
        reply.suggest = [*reply.suggest, "This is for someone else"]


async def respond(talk, name, usage, session):
    turn, call = talk.turn, talk.call
    asking = nlu.question(turn.text)
    if asking:
        answer = await talk.ask()
        if answer:
            return answer
        name = None if name not in ("track", "cart") else name
    reading = asking or turn.look
    settings = planner.config()
    if name in ("yes", "soft") and settings and turn.context:
        # Without a ticket or an offer, "yes" answers the model's last question.
        if not turn.confirmation_id and not turn.offers:
            if not (await call("view_cart")).items:
                name = None
    if not name and not reading and talk.now.clarify and nlu.paying(turn.text):
        name, turn.payment = "pay", nlu.paying(turn.text)
    if name:
        return await talk.command(name)
    if asking and not settings:
        return (
            await talk.browse(nlu.clean(turn.text))
            if talk.now.query
            else rules.Reply(
                text="I can help with food orders. Which dish or cuisine would you like?"
            )
        )
    reply = None if reading else await talk.gate()
    if reply:
        return reply
    if not settings:
        return await talk.reply()
    text = nlu.clean(turn.text).rstrip(".!")
    # Clear edits such as "make it two" need no model. Anything else goes to it.
    cart = await call("view_cart") if talk.account.holding() else Result()
    home = cart.items[0].restaurant_id if cart.items else ""
    if not reading:
        if talk.statement(text, cart):
            return await talk.noted(cart)
        if re.fullmatch(nlu.NO_LIMIT, text):
            return await talk.unlimit()
        edited = await talk.edit(text, cart) if cart.items else None
        if edited and edited.text != rules.WHICH:
            return edited
        if home and re.search(r"\b(?:remove|delete|drop)", text):
            return rules.Reply(text=rules.WHICH + " Your cart is unchanged.")
        if not cart.items and not turn.context and rules.EDITS.match(text):
            return rules.Reply(text=rules.NOTHING)
        # Nothing to search for, so ask. After a question of ours the model reads the answer.
        asked = turn.context and turn.context[-1].answer.rstrip().endswith("?")
        if nlu.vague(text) and not asked:
            return rules.Reply(text=rules.UNCLEAR, suggest=rules.STARTERS)
    if nlu.browsing(text) and talk.now.restaurant_name and not talk.now.query:
        return await talk.browse(text)  # A menu needs no judgement.
    tools = (await session.list_tools()).tools
    try:
        text, result = await planner.run(
            turn, talk.p, call, tools, usage, settings, talk.now, talk.prior, home
        )
    except planner.AgentError as e:
        # The backup is always labelled, and never runs after the cart has changed.
        if (
            turn.patient
            or usage.get("changed")
            or os.getenv("LLM_FALLBACK", "1") != "1"
        ):
            raise
        usage["fallback"] = str(e)
        return await talk.unaided(reading)
    if usage.get("unavailable"):
        return await talk.unaided(reading, tried=True)
    if usage.get("changed"):
        return await talk.added(result, cart)
    if result and result.confirmation_id:
        # The model may ask for a preview, but the stated limits still decide.
        return await talk.show()
    if usage.get("found") and not text:
        head = "I couldn't find exactly that." if usage.get("strayed") else ""
        return talk.present(result.items, head or "Here is what I found.", first=home)
    return rules.Reply(text=text, result=result)


def summarize(name, args, r):
    """One readable trace line. Tickets never appear in it."""
    hide = {"confirmation_id", "limit", "offset"}
    dull = (None, "", [], 100000, 10000, 0, "rating")
    shown = {
        k: v
        for k, v in args.items()
        if k not in hide
        and v not in dull
        and (k, v) not in (("min_spice", 0), ("max_spice", 5))
    }
    detail = ", ".join(f"{k}={v}" for k, v in shown.items())
    if not r.ok:
        outcome = "needs a second yes" if r.needs_extra_confirmation else r.error
    elif r.order:
        outcome = r.order.status
    elif name in ("search_restaurants", "get_menu"):
        outcome = f"{len(r.items)} dishes"
    else:
        outcome = f"₹{r.total}"
    return f"{name}({detail}) → {outcome}"


async def chat(token, turn):
    queue = asyncio.Queue()
    account = Account(store.identify(token))

    async def produce():
        usage = {"patient": True} if turn.patient else {}
        state = {}
        try:
            async with (
                httpx.AsyncClient(
                    headers={"Authorization": "Bearer " + token}, trust_env=False
                ) as http,
                streamable_http_client(MCP_URL, http_client=http) as (read, write, _),
                ClientSession(read, write) as session,
            ):
                await session.initialize()

                async def call(name, **args):
                    res = await session.call_tool(name, args)
                    if not res.structuredContent:
                        raise Rejected("Tool failed. Check your request.")
                    result = Result.model_validate(res.structuredContent)
                    await queue.put(
                        {
                            "tool": name,
                            "ok": result.ok,
                            "summary": summarize(name, args, result),
                        }
                    )
                    if not result.ok and not result.needs_extra_confirmation:
                        raise Rejected(result.error)
                    return result

                try:
                    async with asyncio.timeout(540 if turn.patient else 120):
                        reply = await handle(turn, call, usage, session, account, state)
                except (planner.AgentError, TimeoutError) as e:
                    usage["error"] = str(e) or "Timeout"
                    reply = rules.Reply(text=usage["error"])
                for line in (reply.lead or reply.text).splitlines(keepends=True):
                    await queue.put({"delta": line})
                usage.pop("patient", None)
                await queue.put(
                    {
                        "message": reply.text,
                        "result": reply.result.model_dump() if reply.result else None,
                        **reply.model_dump(exclude={"text", "result"}),
                        "usage": usage,
                    }
                )
        except Exception:
            import logging

            logging.exception("Agent failed")
            await queue.put(
                {"error": "Agent unavailable. Check your cart before retrying."}
            )
        finally:
            await queue.put(None)

    task = asyncio.create_task(produce())
    try:
        while (event := await queue.get()) is not None:
            yield json.dumps(event) + "\n"
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
