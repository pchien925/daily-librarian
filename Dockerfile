FROM python:3.14-slim
WORKDIR /app
# Show each log line at once instead of when the job ends.
ENV PYTHONUNBUFFERED=1

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY main.py scraper.py converter.py store.py ./

# The job does not need root. 777 because run-daily.sh runs it as the host's user,
# whose id is not known here.
RUN mkdir articles out && chmod 777 articles out
USER nobody

# Both "docker run <image>" and "docker run <image> main.py" run the job.
ENTRYPOINT ["python"]
CMD ["main.py"]
