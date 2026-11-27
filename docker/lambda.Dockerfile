FROM public.ecr.aws/lambda/python:3.12
COPY pyproject.toml ${LAMBDA_TASK_ROOT}/build/
COPY src ${LAMBDA_TASK_ROOT}/build/src
RUN pip install --no-cache-dir ${LAMBDA_TASK_ROOT}/build --target ${LAMBDA_TASK_ROOT} && rm -rf ${LAMBDA_TASK_ROOT}/build
CMD ["pokemanager.pipeline.handlers.identify_handler"]
