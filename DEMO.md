# Demo script

About eight minutes. Start with `python run.py baseline`, or `python run.py gemini` with a key. Sign in with a new account in Bengaluru, vegetarian, budget ₹1,000. Dish names below are from the supplied data. Orders and payments are simulated.

| Step | Say or do | What to show |
| --- | --- | --- |
| 1. Genie decides | **Pick something that reaches me in 30 minutes** | One dish with price, time and reason. The cart is still empty. |
| 2. Agree | **add it**, then **checkout** | A preview with items, time, total and address. Nothing is ordered. |
| 3. Not a yes | **yeah… wait**, then **checkout** and **yes** | Waiting ends the checkout. A fresh one and a clear yes place one order. |
| 4. New allergy | **show me dabeli**, **actually I'm allergic to gluten**, **first one** | The allergy is saved and the first one is no longer offered. |
| 5. Price limit | **add one masala dosa under 300**, then **make it two** | ₹544 is over the limit, so the cart stays at one. |
| 6. Notes | **make it extra spicy and don't ring the bell**, then **Edit note** in the cart | The kitchen note sits under the dish, the bell under delivery. A saved note closes an open review. |
| 7. Change a placed order | Place it, press **Edit order**, add a dish, **Review changes**, **Confirm changes** | Old and new total, the difference, the same order number, and a countdown that did not restart. |
| 8. Friends | **Order with friends**, open the link in a private window, add a dish as a friend with a dairy allergy, then press **Split** | Each person is checked against their own allergies. The shares add up to the total. |
| 9. A friend changes a dish | Open checkout, then change the friend's dish | The old checkout stops working. |
| 10. Proof | Open **See how Genie is tested**, then **200 development cases**, and find **TC-124** | A replay with tool calls and saved state, before and after. Say that these cases are not unseen. |

**Questions to expect**

- *Can the model place an order?* No. It is never offered that tool, and the server needs an unused ticket for the exact cart.
- *Is 760 of 800 the real quality?* No. It shows that known problems are fixed. On 40 new requests the rules managed 26.
- *Has the new version run with Gemini?* Yes, once on the live site on 26 December: 35 of the 40 supplied requests, 0 violations. The other 5 have no matching dish in the data. The 200 cases have only been run with the rules.
