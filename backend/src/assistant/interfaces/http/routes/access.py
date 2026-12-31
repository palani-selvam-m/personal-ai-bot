"""What each person lets their own bot do. Only they can change it, and only here: no tool can."""

from typing import Literal

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel

from assistant.domain.policies.control import CONTROLLED, LEVELS, Level, level_from
from assistant.domain.policies.team_chart import ROLES
from assistant.interfaces.http.middleware.access import require_trusted
from assistant.interfaces.http.middleware.current_user import CurrentUser

router = APIRouter(prefix="/access", dependencies=[Depends(require_trusted)])


class Rule(BaseModel):
    connector: Literal["teams", "erp", "gmail"]
    level: Level


@router.get("")
async def my_rules(request: Request, user: CurrentUser) -> dict:
    """With who may ask this user's bot: everyone above, the nearest first."""
    if not user.rules.configured:
        return {"configured": False, "levels": {}, "asking": []}
    org, asking = request.app.state.container.org, []
    if org.configured:
        chart, person = await org.chart(), user.identity.id
        while leader := chart.leader(person):
            asking.append({"name": leader.name, "role": ROLES[leader.role]})
            person = leader.user_id
    chosen = await user.rules.chosen()
    levels = {connector: level_from(chosen, connector) for connector in CONTROLLED}
    return {"configured": True, "levels": levels, "asking": asking}


@router.put("", status_code=204)
async def choose(body: Rule, user: CurrentUser) -> None:
    choices = {str(kind): str(choice) for kind, choice in LEVELS[body.level].items()}
    await user.rules.choose(body.connector, choices)
