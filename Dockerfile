FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt && useradd --create-home genie && mkdir /data && chown genie /data
COPY app.py account.py lifecycle.py remarks.py amendments.py remarks_chat.py amend_chat.py answers.py language.py mealplan.py weather.py cards.py context.py demo.py groups.py places.py report.py quota.py providers.py connection.py gemini_api.py planner.py agent.py rules.py portions.py nlu.py gateway.py commerce.py store.py domain.py ./
COPY evaluation.json evaluation-gemini.json evaluation-cases.json ./
COPY web/ web/
COPY data/ data/
ENV TWIGGY_DB=/data/twiggy.db PYTHONDONTWRITEBYTECODE=1
USER genie
EXPOSE 8000
# Hosting platforms choose the port through PORT.
CMD ["sh","-c","exec python -m uvicorn app:app --host 0.0.0.0 --port ${PORT:-8000} --proxy-headers --forwarded-allow-ips=*"]
