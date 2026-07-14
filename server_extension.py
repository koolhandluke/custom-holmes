import logging
import os

import requests
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from holmes.core.conversations import build_chat_messages
from holmes.core.tools import PrerequisiteCacheMode, ToolsetTag
from holmes.core.tools_utils.filesystem_result_storage import tool_result_storage

logger = logging.getLogger(__name__)

SPINNAKER_BASE_URL = os.environ.get("SPINNAKER_BASE_URL", "")
# Set SPINNAKER_STUB=true to skip the real Gate call and use fake failed stages.
# Useful for local testing without a Spinnaker instance.
SPINNAKER_STUB = os.environ.get("SPINNAKER_STUB", "false").lower() == "true"


class SpinnakerInvestigateRequest(BaseModel):
    execution_id: str
    pipeline_name: str | None = None  # optional, enriches the prompt


class SpinnakerInvestigateResponse(BaseModel):
    analysis: str
    execution_id: str
    failed_stages: list[str]


def _get_failed_stages(execution_id: str) -> list[dict]:
    """
    Returns [{"name": str, "error": str}, ...] for every TERMINAL stage
    in the given Spinnaker pipeline execution.

    TODO: mTLS — create a requests.Session and set:
        session.cert  = ("/etc/spinnaker-mtls/tls.crt", "/etc/spinnaker-mtls/tls.key")
        session.verify = "/etc/spinnaker-mtls/ca.crt"
    Mount the Secret via Helm values:
        spinnakerMtls:
          secretName: spinnaker-mtls-cert   # keys: tls.crt, tls.key, ca.crt
    """
    if SPINNAKER_STUB:
        logger.info("SPINNAKER_STUB=true — returning fake failed stages")
        return [
            {
                "name": "Deploy to Staging",
                "error": "Timeout waiting for instances to become healthy after 10 minutes",
            },
            {
                "name": "Run Integration Tests",
                "error": "Connection refused: test runner could not reach staging endpoint",
            },
        ]

    if not SPINNAKER_BASE_URL:
        raise HTTPException(
            status_code=500,
            detail="SPINNAKER_BASE_URL is not set and SPINNAKER_STUB is not enabled",
        )

    url = f"{SPINNAKER_BASE_URL}/pipelines/{execution_id}"
    logger.info(f"Fetching Spinnaker execution from {url}")
    try:
        resp = requests.get(url, timeout=30)
        resp.raise_for_status()
    except requests.RequestException as e:
        raise HTTPException(status_code=502, detail=f"Spinnaker Gate error: {e}")

    execution = resp.json()
    failed = []
    for stage in execution.get("stages", []):
        if stage.get("status") == "TERMINAL":
            # Try the most common error locations in Spinnaker's execution payload
            ctx = stage.get("context", {})
            error = (
                ctx.get("exception", {}).get("message")
                or (ctx.get("kato.tasks") or [{}])[-1]
                .get("resultObjects", [{}])[-1]
                .get("failureMessage")
                or "unknown error"
            )
            failed.append({"name": stage.get("name", "unnamed"), "error": error})

    if not failed:
        raise HTTPException(
            status_code=404,
            detail=f"No TERMINAL stages found in execution {execution_id}",
        )

    return failed


def create_spinnaker_router(config, dal, server_tracer):
    router = APIRouter(tags=["spinnaker"])

    @router.post("/api/spinnaker/investigate", response_model=SpinnakerInvestigateResponse)
    def investigate_spinnaker(req: SpinnakerInvestigateRequest):
        failed_stages = _get_failed_stages(req.execution_id)

        stage_lines = "\n".join(
            f"- Stage '{s['name']}' failed with: {s['error']}" for s in failed_stages
        )
        pipeline_info = f" (pipeline: {req.pipeline_name})" if req.pipeline_name else ""
        ask = (
            f"A Spinnaker pipeline execution {req.execution_id}{pipeline_info} failed.\n"
            f"Failed stages:\n{stage_lines}\n\n"
            f"Investigate the root cause of these failures."
        )

        logger.info(f"Starting Holmes investigation for execution {req.execution_id}")

        skills = config.get_skill_catalog()
        storage = tool_result_storage()
        tool_results_dir = storage.__enter__()
        try:
            ai = config.create_toolcalling_llm(
                dal=dal,
                toolset_tag_filter=[ToolsetTag.CORE, ToolsetTag.CLUSTER],
                enable_all_toolsets_possible=False,
                prerequisite_cache=PrerequisiteCacheMode.DISABLED,
                reuse_executor=True,
                tracer=server_tracer,
                tool_results_dir=tool_results_dir,
            )
            messages = build_chat_messages(
                ask,
                conversation_history=None,
                ai=ai,
                config=config,
                global_instructions=dal.get_global_instructions_for_account(),
                additional_system_prompt=None,
                skills=skills,
            )
            llm_call = ai.call(messages=messages)
        except Exception as e:
            logger.error(f"Holmes investigation failed: {e}", exc_info=True)
            raise HTTPException(status_code=500, detail=str(e))
        finally:
            storage.__exit__(None, None, None)

        return SpinnakerInvestigateResponse(
            analysis=llm_call.result,
            execution_id=req.execution_id,
            failed_stages=[s["name"] for s in failed_stages],
        )

    return router
