from shipyard_devops_agent.webhook_delivery import validate_delivery_id


def test_accepts_valid_delivery_id():
    assert validate_delivery_id(
        "123e4567-e89b-12d3-a456-426614174000"
    )


def test_rejects_missing_delivery_id():
    assert not validate_delivery_id(None)


def test_rejects_invalid_delivery_id():
    assert not validate_delivery_id("not-a-valid-uuid")