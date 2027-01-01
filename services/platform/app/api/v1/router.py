from fastapi import APIRouter

from app.api.v1.admin import router as admin_router
from app.api.v1.ci import router as ci_router
from app.api.v1.data import router as data_router
from app.api.v1.evaluation import router as eval_router
from app.api.v1.experiments import prompt_router, router as experiment_router
from app.api.v1.governance import router as governance_router
from app.api.v1.governance_data import router as governance_data_router
from app.api.v1.health import router as health_router
from app.api.v1.me import router as me_router
from app.api.v1.model_gateway import router as model_gateway_router
from app.api.v1.model_gateway_internal import router as model_gateway_internal_router
from app.api.v1.observability import router as observability_router
from app.api.v1.overview import router as overview_router
from app.api.v1.security import router as security_router

api_router = APIRouter(prefix="/api/v1")
api_router.include_router(health_router, tags=["health"])
api_router.include_router(me_router, tags=["me"])
api_router.include_router(overview_router, tags=["overview"])
api_router.include_router(data_router, tags=["data"])
api_router.include_router(governance_data_router, tags=["ai-governance"])
api_router.include_router(observability_router, tags=["observability"])
api_router.include_router(eval_router, tags=["evaluation"])
api_router.include_router(experiment_router, tags=["experiments"])
api_router.include_router(prompt_router, tags=["experiments"])
api_router.include_router(governance_router, tags=["governance"])
api_router.include_router(ci_router, tags=["ci"])
api_router.include_router(security_router, tags=["security"])
api_router.include_router(model_gateway_router, tags=["model-gateway"])
api_router.include_router(model_gateway_internal_router, tags=["model-gateway-internal"])
api_router.include_router(admin_router, tags=["admin"])
