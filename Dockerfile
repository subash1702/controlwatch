FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
ENV PYTHONPATH=/app/src
# Build the demo data (three runs) at image build time so the dashboard opens with results
RUN python -m controlwatch.pipeline --fresh --no-llm \
 && python -m controlwatch.pipeline --remediate C-01,C-02,C-07 --no-llm \
 && python -m controlwatch.pipeline --remediate C-05,C-10 --no-llm
EXPOSE 8501
CMD ["streamlit", "run", "app/streamlit_app.py", "--server.address=0.0.0.0", "--server.port=8501"]
