from shipyard_devops_agent.delivery_store import DeliveryStore


def test_first_delivery_is_new(tmp_path):
    store = DeliveryStore(tmp_path / "deliveries.db")

    assert store.record_delivery(
        "123e4567-e89b-12d3-a456-426614174000"
    ) is True


def test_duplicate_delivery_is_rejected(tmp_path):
    store = DeliveryStore(tmp_path / "deliveries.db")
    delivery_id = "123e4567-e89b-12d3-a456-426614174000"

    assert store.record_delivery(delivery_id) is True
    assert store.record_delivery(delivery_id) is False


def test_duplicate_is_rejected_after_restart(tmp_path):
    database_path = tmp_path / "deliveries.db"
    delivery_id = "123e4567-e89b-12d3-a456-426614174000"

    first_store = DeliveryStore(database_path)
    assert first_store.record_delivery(delivery_id) is True

    restarted_store = DeliveryStore(database_path)
    assert restarted_store.record_delivery(delivery_id) is False