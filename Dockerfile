FROM rasa/rasa:3.6.21-full

WORKDIR /app
COPY . .

USER root
RUN pip install requests fuzzywuzzy python-Levenshtein rasa-sdk==3.6.2 --quiet

ENTRYPOINT []
CMD ["bash", "-c", "rasa run actions --port 5055 & sleep 5 && rasa run --enable-api --cors '*' --port 7860 --model models/ --endpoints endpoints.yml --credentials credentials.yml"]
