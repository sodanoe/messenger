"""Offline unit checks for the opt-in realtime baseline and frame injector."""
import json
from pathlib import Path
import tempfile

import pytest

from tests.local.realtime_baseline import (
    BaselineError, FramePlan, elapsed, recovery_summary, require_realtime, timings, verify_topology,
)


def test_timing_summary_nearest_rank_and_goal():
    assert elapsed(1_000_000, 3_500_000) == 2.5
    assert elapsed(3, 1) == 0
    assert timings([3,5,1,2,4]) == {
        "samples":5,"p50_ms":3,"p95_ms":5,"min_ms":1,"max_ms":5,
    }
    assert recovery_summary([1,3000])["sample_meets_goal"]
    assert not recovery_summary([1,3001])["sample_meets_goal"]
    with pytest.raises(BaselineError):
        timings([float("inf")])


def test_frame_plan_only_reorders_real_target_frames_and_duplicates_actual_creation():
    plan=FramePlan()
    plan.message_id=13
    plan.duplicate_marker="local synthetic marker"

    def frame(kind, **fields):
        return json.dumps({"type":kind, **fields})

    other=frame("message_edited",message_id=14,content="other")
    assert plan.route(other)==[other]
    edit=frame("message_edited",message_id=13,content="new")
    reaction=frame("reaction_update",message_id=13,reactions=[])
    assert plan.route(edit)==[]
    assert plan.route(reaction)==[reaction,edit]
    assert plan.delivered==["reaction_update","message_edited"]

    creation=frame("new_message",id=17,content=plan.duplicate_marker)
    assert plan.route(creation)==[creation,creation]
    unrelated=frame("message_deleted",message_id=18)
    assert plan.route(unrelated)==[unrelated]
    deletion=frame("message_deleted",message_id=17)
    assert plan.route(deletion)==[deletion,creation]
    assert plan.stale_replay_count == plan.duplicate_count == 1
    assert plan.creation is None


def env_for(root):
    return {
        "MESSENGER_LOCAL_QA":"1","MESSENGER_LOCAL_QA_ROOT":str(root),
        "MESSENGER_LOCAL_QA_NONCE":"a"*64,"MEDIA_DIR":str(root/"media"),
        "BASE_URL":"http://127.0.0.1:49153/api/v1",
        "SECOND_BASE_URL":"http://127.0.0.1:49154/api/v1",
        "DATABASE_URL":"postgresql+asyncpg://synthetic@127.0.0.1:49155/messenger",
        "REDIS_URL":"redis://127.0.0.1:49156/0",
        "MESSENGER_REALTIME_BASELINE":"1","MESSENGER_QA_DB_CONTAINER":"b"*64,
        "MESSENGER_QA_REDIS_CONTAINER":"c"*64,"WEB_URL":"http://127.0.0.1:49157",
        "MESSENGER_QA_TOXI_URL":"http://127.0.0.1:49158",
        "MESSENGER_RT_RECEIVER_REDIS_URL":"redis://127.0.0.1:49159/0",
        "MESSENGER_RT_BROWSER_API_URL":"http://127.0.0.1:49160/api/v1",
    }


def test_guard_refuses_remote_default_and_shared_receiver_ports():
    with tempfile.TemporaryDirectory(prefix="messenger-local-qa-") as directory:
        root=Path(directory)
        (root/"media").mkdir()
        (root/".qa-marker").write_text("a"*64)
        env=env_for(root)
        require_realtime(env)
        for override in (
            {"WEB_URL":"https://example.invalid"}, {"MESSENGER_RT_RECEIVER_REDIS_URL":"redis://127.0.0.1:6379/0"},
            {"MESSENGER_RT_BROWSER_API_URL":env["SECOND_BASE_URL"]},
            {"MESSENGER_REALTIME_BASELINE":"0"},{"MESSENGER_QA_REDIS_CONTAINER":"bad-container"},
        ):
            with pytest.raises(BaselineError):
                require_realtime({**env,**override})
        with pytest.raises(RuntimeError):
            require_realtime({**env,"MESSENGER_LOCAL_QA_NONCE":"d"*64})


def test_proxy_topology_checks_exact_receiver_route():
    env=env_for(Path("/tmp/unused"))
    data={
        "redis":{"listen":"127.0.0.1:49156","upstream":"127.0.0.1:49161","enabled":True},
        "redis_receiver":{"listen":"127.0.0.1:49159","upstream":"127.0.0.1:49161","enabled":True},
        "receiver_api":{"listen":"127.0.0.1:49160","upstream":"127.0.0.1:49154","enabled":True},
    }
    verify_topology(data,env)
    for name,key,value in (
        ("redis_receiver","upstream","10.0.0.1:6379"),
        ("receiver_api","upstream","127.0.0.1:49153"),
        ("redis","listen","127.0.0.1:6379"),
        ("receiver_api","enabled",False),
    ):
        altered={**data,name:{**data[name],key:value}}
        with pytest.raises(BaselineError):
            verify_topology(altered,env)
