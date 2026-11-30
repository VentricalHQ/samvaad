"""GET /api/candidate-replies, POST .../{id}/approve and .../{id}/reject (TECH-91): the replies the writer spoke, for a person to review."""
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from voice_agent.candidate_replies import AlreadyDecided, CandidateStore, NotFound, STATUSES


class Approve(BaseModel):
    by: str
    reply_text: str | None = None  # an edited reply (checked like any spoken text); None approves it as it was spoken


class Reject(BaseModel):
    by: str
    reason: str | None = None


def create_router(store: CandidateStore, library=None) -> APIRouter:
    """`library`: the objection library; an approved reply becomes an approved answer of its moment there (when the moment is a known type or topic)."""
    router = APIRouter()

    def problem(reasons: list[str]) -> HTTPException:
        return HTTPException(422, {"code": "invalid", "field": "reply_text", "reason": "; ".join(reasons)})

    def check(row: dict, text: str) -> list[str]:
        from voice_agent.objections import claims_check  # noqa: PLC0415
        from voice_agent.personas import DEFAULT, load_persona  # noqa: PLC0415
        from voice_agent.reply_writer.checks import check_reply  # noqa: PLC0415

        try:
            gender = load_persona(row.get("persona") or DEFAULT).gender
        except KeyError:
            gender = "female"
        found = check_reply(text, gender, row.get("customer_text"), row.get("label"))
        if claim := claims_check(text):
            found.append(f"claim check: {claim}")
        return found

    @router.get("/api/candidate-replies")
    def list_candidates(status: str = "pending", limit: int = 50):
        if status not in STATUSES:
            raise HTTPException(422, {"code": "invalid", "field": "status", "reason": f"status must be one of {', '.join(STATUSES)}"})
        return store.list(status, limit)

    @router.post("/api/candidate-replies/{cid}/approve")
    def approve(cid: str, body: Approve):
        try:
            row = store.get(cid)
        except NotFound:
            raise HTTPException(404, "no such candidate reply") from None
        if row["status"] != "pending":
            raise HTTPException(409, f"this reply is already {row['status']}")
        if not body.by.strip():
            raise HTTPException(422, {"code": "invalid", "field": "by", "reason": "by (who approves) is required"})
        text = (body.reply_text if body.reply_text is not None else row["reply_text"]).strip()
        if body.reply_text is not None and text != row["reply_text"] and (reasons := check(row, text)):
            raise problem(reasons)  # an edited reply is checked like new-questions; the spoken one passed the writer's own checks
        if library is not None and row.get("label"):
            from voice_agent.objections import ClaimError, DuplicateError  # noqa: PLC0415

            try:
                library.add(row["label"], "rebuttal", text, status="approved", created_by="candidate_reply", call_id=row.get("call_id"), persona=row.get("persona"))
            except DuplicateError:
                pass  # already an approved answer: the reply is approved all the same
            except ClaimError as exc:
                raise HTTPException(422, {"code": "invalid", "field": "reply_text", "reason": str(exc)}) from None
            except ValueError:
                pass  # a moment that is not a library type or topic: the reply is approved, there is just no bank row for it
        return store.decide(cid, "approved", body.by, text)

    @router.post("/api/candidate-replies/{cid}/reject")
    def reject(cid: str, body: Reject):
        try:
            return store.decide(cid, "rejected", body.by, reason=body.reason)
        except NotFound:
            raise HTTPException(404, "no such candidate reply") from None
        except AlreadyDecided as exc:
            raise HTTPException(409, f"this reply is already {exc}") from None

    return router
