import json
import os

from fastapi import Depends, HTTPException

from caldera.shared.contracts import Review, digest, scrub
from caldera.shared.db import factory, one, run, snapshot
from caldera.shared.http import application, scope

app = application()


async def submit(s, i, review, actor):
    from caldera.worker.engine import verify

    data = review.model_dump()
    for k in ("resolution", "corrected_cause", "supersede"):
        if data[k]:
            data[k] = scrub(data[k])
    fid = digest([i, actor, data])
    incident = await one(s, "SELECT revision,status FROM incidents WHERE id=:i FOR UPDATE", i=i)
    if not incident:
        raise HTTPException(404, "Unknown incident")
    if incident.revision != review.revision:
        raise HTTPException(409, "Stale revision")
    if await one(s, "SELECT id FROM feedback WHERE id=:f", f=fid):
        return fid
    job = await one(
        s,
        """SELECT id,result FROM jobs JOIN revisions ON job_id=id
    WHERE incident_id=:i AND revision=:r""",
        i=i,
        r=review.revision,
    )
    if not job:
        raise HTTPException(409, "Investigation incomplete")
    if not set(review.evidence_ids) <= {e["id"] for e in job.result["evidence"]}:
        raise HTTPException(422, "Unknown evidence")
    if review.verified:
        # The incident row serializes concurrent reviewers. A different verification
        # must never look successful if the unique knowledge version already exists.
        if await one(
            s,
            "SELECT 1 FROM knowledge WHERE incident_id=:i AND revision=:r",
            i=i,
            r=review.revision,
        ):
            raise HTTPException(409, "Revision already verified")
        try:
            await verify(
                s, await snapshot(s, i, review.revision), job.result, dict(data, reviewer=actor)
            )
        except ValueError:
            raise HTTPException(422, "Invalid verification") from None
    await run(
        s,
        "INSERT INTO feedback(id,job_id,reviewer,body) VALUES(:f,:j,:a,CAST(:b AS jsonb))",
        f=fid,
        j=job.id,
        a=actor,
        b=json.dumps(data),
    )
    if review.resolve:
        await run(s, "UPDATE incidents SET status='resolved' WHERE id=:i", i=i)
    return fid


@app.post("/v1/incidents/{iid}/feedback", dependencies=[Depends(scope("REVIEW"))])
async def feedback(iid: str, review: Review):
    async with factory().begin() as s:
        return {
            "feedback_id": await submit(
                s, iid, review, "reviewer-" + digest(os.environ["REVIEW_TOKEN"])[:12]
            )
        }
