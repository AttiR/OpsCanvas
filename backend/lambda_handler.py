"""
OpsCanvas — Lambda Handler
============================
Mangum wraps the FastAPI app for AWS Lambda + API Gateway.
Same pattern as Sourciq (Agent 2).
"""

from mangum import Mangum
from main import app

handler = Mangum(app, lifespan="off")
