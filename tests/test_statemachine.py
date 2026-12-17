import json
from pathlib import Path

ASL = json.loads((Path(__file__).parent.parent / "infra" / "statemachine.asl.json").read_text())["States"]


def test_every_task_but_review_falls_back_to_review():
    for name, st in ASL.items():
        if st["Type"] == "Task" and name != "EnqueueReview":
            assert any(c["Next"] == "EnqueueReview" and c["ResultPath"] == "$.error" for c in st.get("Catch", [])), name


def test_replayed_upload_ends_without_validation():
    assert ASL["Extract"]["Next"] == "Claimed"
    choice = ASL["Claimed"]["Choices"][0]
    assert choice["Variable"] == "$.skip" and ASL[choice["Next"]]["Type"] == "Succeed"
    assert ASL["Claimed"]["Default"] == "Validate"
