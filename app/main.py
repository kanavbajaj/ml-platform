import time
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, Response
from pydantic import BaseModel
from sklearn.datasets import load_iris
from sklearn.linear_model import LogisticRegression
from prometheus_client import (
    Counter, Histogram, Gauge, generate_latest, CONTENT_TYPE_LATEST,
)

REQUESTS = Counter("http_requests_total", "Total HTTP requests", ["method", "path", "status"])
LATENCY = Histogram(
    "http_request_duration_seconds", "Request latency in seconds", ["path"],
    buckets=(0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5),
)
IN_FLIGHT = Gauge("http_requests_in_flight", "Requests currently being handled")

state = {"model": None}


@asynccontextmanager
async def lifespan(app: FastAPI):
    X, y = load_iris(return_X_y=True)
    state["model"] = LogisticRegression(max_iter=200).fit(X, y)
    yield


app = FastAPI(lifespan=lifespan)


@app.middleware("http")
async def record_metrics(request: Request, call_next):
    path = request.url.path
    IN_FLIGHT.inc()
    start = time.perf_counter()
    status = 500
    try:
        response = await call_next(request)
        status = response.status_code
        return response
    finally:
        LATENCY.labels(path).observe(time.perf_counter() - start)
        REQUESTS.labels(request.method, path, str(status)).inc()
        IN_FLIGHT.dec()


class Features(BaseModel):
    values: list[float]


@app.get("/healthz")
def healthz():
    return {"status": "alive"}


@app.get("/readyz")
def readyz(response: Response):
    if state["model"] is None:
        response.status_code = 503
        return {"status": "not ready"}
    return {"status": "ready"}


@app.post("/predict")
def predict(f: Features):
    return {"class": int(state["model"].predict([f.values])[0])}


@app.get("/metrics")
def metrics():
    return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)