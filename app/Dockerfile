FROM public.ecr.aws/lambda/python:3.12

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Download the embedding model while building, so Lambda never fetches it at run time.
ENV FASTEMBED_CACHE=/opt/models
RUN python -c "from fastembed import TextEmbedding; TextEmbedding('BAAI/bge-small-en-v1.5', cache_dir='/opt/models')" \
    && chmod -R a+rX /opt/models
ENV HF_HUB_OFFLINE=1

COPY *.py ${LAMBDA_TASK_ROOT}/

# Each Lambda function overrides this with its own handler.
CMD ["chat.handler"]
