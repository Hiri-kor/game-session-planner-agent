"""계획 관리 라우터 (F3015, F3016)"""
from fastapi import APIRouter, HTTPException, Response

from ..schemas import PlanIn, PlanOut, PlanSaved
from ..stores import plan_store

router = APIRouter(prefix="/api/plans", tags=["plans"])
NOT_FOUND = "그런 계획이 없습니다."


@router.post("", response_model=PlanSaved, status_code=201)
def create_plan(body: PlanIn):
    """계획을 저장한다. 같은 날 시간이 겹치는 계획이 있어도 저장하고 overlaps 로 알린다."""
    plan, overlaps = plan_store.create(body.to_store())
    return {"plan": plan, "overlaps": overlaps}


@router.get("", response_model=list[PlanOut])
def list_plans():
    return plan_store.list_all()


@router.get("/{plan_id}", response_model=PlanOut)
def get_plan(plan_id: int):
    plan = plan_store.get(plan_id)
    if plan is None:
        raise HTTPException(status_code=404, detail=NOT_FOUND)
    return plan


@router.put("/{plan_id}", response_model=PlanSaved)
def update_plan(plan_id: int, body: PlanIn):
    plan, overlaps = plan_store.update(plan_id, body.to_store())
    if plan is None:
        raise HTTPException(status_code=404, detail=NOT_FOUND)
    return {"plan": plan, "overlaps": overlaps}


@router.delete("/{plan_id}", status_code=204)
def delete_plan(plan_id: int):
    if not plan_store.delete(plan_id):
        raise HTTPException(status_code=404, detail=NOT_FOUND)
    return Response(status_code=204)
