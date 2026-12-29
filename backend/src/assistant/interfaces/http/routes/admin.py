"""The team chart. Only admins, and only on the computer running the app."""

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from assistant.domain.policies.team_chart import Chart, as_tree
from assistant.infrastructure.org.team_chart import TEST_USERS
from assistant.interfaces.http.middleware.current_user import CurrentUser
from assistant.interfaces.http.middleware.local_only import require_local


def require_admin(request: Request, user: CurrentUser) -> None:
    settings = request.app.state.container.settings
    if not settings.onboarding_enabled:
        return  # one user, on their own computer
    admins = {email.strip().lower() for email in settings.admin_emails.split(",")}
    if user.email.lower() not in admins - {""}:
        raise HTTPException(403, "Only an admin can open this. Add your email to ADMIN_EMAILS.")


router = APIRouter(
    prefix="/admin", dependencies=[Depends(require_local), Depends(require_admin)]
)


class NewChart(BaseModel):
    tops: list[str] = Field(max_length=500)
    links: dict[str, str] = Field(max_length=500)


@router.get("/chart")
def get_chart(request: Request) -> dict:
    chart = request.app.state.container.team_chart.chart()
    return {
        "people": [{"email": e, "name": n} for e, n in TEST_USERS.items()],
        "tops": chart.tops,
        "links": chart.links,
        "teams": as_tree(chart),
    }


@router.put("/chart", status_code=204)
def save_chart(body: NewChart, request: Request) -> None:
    request.app.state.container.team_chart.save(Chart(body.tops, body.links))


@router.delete("/chart", status_code=204)
def reset_chart(request: Request) -> None:
    """Back to the sample team."""
    request.app.state.container.team_chart.reset()
