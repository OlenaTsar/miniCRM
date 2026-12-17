import pytest
from django.utils.dateparse import parse_datetime

from .factories import NoteFactory, DealFactory, ContactFactory
from crm_app.models import Note


@pytest.mark.django_db
class TestNotesEndpoint:
    # /api/notes/
    # GET
    def test_admin_can_list_only_own_notes(self, admin_client, admin_user):
        admin_notes = NoteFactory.create_batch(3, created_by=admin_user)
        NoteFactory.create_batch(2)

        res = admin_client.get("/api/notes/")

        assert res.status_code == 200
        assert len(res.data) == 3

        # список з id, які повинні повернутись
        ids = [str(note.id) for note in admin_notes]

        for note_data in res.data:
            assert note_data["id"] in ids

    def test_manager_can_list_only_own_notes(self, manager_client, manager_user):
        manager_notes = NoteFactory.create_batch(3, created_by=manager_user)
        NoteFactory.create_batch(2)

        res = manager_client.get("/api/notes/")

        assert res.status_code == 200
        assert len(res.data) == 3

        # список з id, які повинні повернутись
        ids = [str(note.id) for note in manager_notes]

        for note_data in res.data:
            assert note_data["id"] in ids

    def test_sales_rep_can_list_only_own_notes(self, sales_rep_client, sales_rep_user):
        sales_rep_notes = NoteFactory.create_batch(3, created_by=sales_rep_user)
        NoteFactory.create_batch(2)

        res = sales_rep_client.get("/api/notes/")

        assert res.status_code == 200
        assert len(res.data) == 3

        # список з id, які повинні повернутись
        ids = [str(note.id) for note in sales_rep_notes]

        for note_data in res.data:
            assert note_data["id"] in ids

    def test_employee_cannot_list_notes(self, employee_client):
        NoteFactory.create_batch(3)
        res = employee_client.get("/api/notes/")
        assert res.status_code == 403

    def test_unauthenticated_cannot_list_notes(self, api_client):
        NoteFactory.create_batch(3)
        res = api_client.get("/api/notes/")
        assert res.status_code == 401

    def test_list_response_fields(self, admin_client, admin_user):
        note = NoteFactory(created_by=admin_user)
        res = admin_client.get(f"/api/notes/")

        note_data = res.data[0]
        assert note_data["id"] == str(note.id)
        assert note_data["title"] == note.title
        assert note_data["text"] == note.text
        assert parse_datetime(note_data["created_at"]) == note.created_at
        assert note_data["created_by"] == note.created_by.id
        assert note_data["contact"] == note.contact.id
        assert note_data["deal"] == note.deal.id

    # POST
    def test_admin_can_create_note(self, admin_client, admin_user):
        deal = DealFactory(assigned_to=admin_user)
        contact = ContactFactory()
        data = {
            "title": "Test",
            "text": "Note text",
            "deal": deal.id,
            "contact": contact.id,
        }
        res = admin_client.post("/api/notes/", data=data, format="json")
        assert res.status_code == 201

        note = Note.objects.get(id=res.data["id"])
        assert note.title == data["title"]
        assert note.text == data["text"]
        assert note.created_by == admin_user
        assert note.contact == contact
        assert note.deal == deal

    def test_manager_can_create_note(self, manager_client, manager_user):
        deal = DealFactory(assigned_to=manager_user)
        contact = ContactFactory()
        data = {
            "title": "Test",
            "text": "Note text",
            "deal": deal.id,
            "contact": contact.id,
        }
        res = manager_client.post("/api/notes/", data=data, format="json")
        assert res.status_code == 201

        note = Note.objects.get(id=res.data["id"])
        assert note.title == data["title"]
        assert note.text == data["text"]
        assert note.created_by == manager_user
        assert note.contact == contact
        assert note.deal == deal

    def test_sales_rep_can_create_note(self, sales_rep_client, sales_rep_user):
        deal = DealFactory(assigned_to=sales_rep_user)
        contact = ContactFactory()
        data = {
            "title": "Test",
            "text": "Note text",
            "deal": deal.id,
            "contact": contact.id,
        }
        res = sales_rep_client.post("/api/notes/", data=data, format="json")
        assert res.status_code == 201

        note = Note.objects.get(id=res.data["id"])
        assert note.title == data["title"]
        assert note.text == data["text"]
        assert note.created_by == sales_rep_user
        assert note.contact == contact
        assert note.deal == deal

    def test_create_note_fails_if_deal_does_not_assign_to_user(self, admin_client):
        deal = DealFactory()
        data = {
            "title": "Test",
            "deal": deal.id,
        }
        res = admin_client.post("/api/notes/", data=data, format="json")
        assert res.status_code == 400

    def test_create_note_uses_deal_contact_when_contact_is_not_provided(self, admin_client, admin_user):
        deal = DealFactory(assigned_to=admin_user)
        data = {
            "title": "Test",
            "deal": deal.id,
        }
        res = admin_client.post("/api/notes/", data=data, format="json")
        assert res.status_code == 201

        note = Note.objects.get(id=res.data["id"])
        assert note.contact == deal.contact

    def test_employee_cannot_create_note(self, employee_client):
        data = {
            "title": "Test",
        }
        res = employee_client.post("/api/notes/", data=data, format="json")
        assert res.status_code == 403

    def test_create_note_without_required_fields_fails(self, admin_client):
        res = admin_client.post("/api/notes/")

        assert res.status_code == 400
        assert "title" in res.data

    # /api/notes/{note-id}/
    # retrieve
    def test_admin_can_retrieve_own_note(self, admin_client, admin_user):
        note = NoteFactory(created_by=admin_user)
        res = admin_client.get(f"/api/notes/{note.id}/")
        assert res.status_code == 200

    def test_admin_cannot_retrieve_other_user_note(self, admin_client):
        note = NoteFactory()

        res = admin_client.get(f"/api/notes/{note.id}/")
        assert res.status_code == 404

    def test_manager_can_retrieve_own_note(self, manager_client, manager_user):
        note = NoteFactory(created_by=manager_user)
        res = manager_client.get(f"/api/notes/{note.id}/")
        assert res.status_code == 200

    def test_manager_cannot_retrieve_other_user_note(self, manager_client):
        note = NoteFactory()

        res = manager_client.get(f"/api/notes/{note.id}/")
        assert res.status_code == 404

    def test_sales_rep_can_retrieve_own_note(self, sales_rep_client, sales_rep_user):
        note = NoteFactory(created_by=sales_rep_user)
        res = sales_rep_client.get(f"/api/notes/{note.id}/")
        assert res.status_code == 200

    def test_sales_rep_cannot_retrieve_other_user_note(self, sales_rep_client):
        note = NoteFactory()

        res = sales_rep_client.get(f"/api/notes/{note.id}/")
        assert res.status_code == 404

    def test_employee_cannot_retrieve_note(self, employee_client):
        note = NoteFactory()

        res = employee_client.get(f"/api/notes/{note.id}/")
        assert res.status_code == 403

    # partial_update
    def test_admin_can_update_own_note(self, admin_client, admin_user):
        note = NoteFactory(created_by=admin_user)
        new_data = {
            "title": "New title",
            "text": "New text",
            "contact": ContactFactory().id,
            "deal": DealFactory(assigned_to=admin_user).id,
        }
        res = admin_client.patch(f"/api/notes/{note.id}/", data=new_data, format="json")
        assert res.status_code == 200

        note.refresh_from_db()
        assert new_data["title"] == note.title
        assert new_data["text"] == note.text
        assert new_data["contact"] == note.contact.id
        assert new_data["deal"] == note.deal.id

    def test_admin_can_not_update_other_user_note(self, admin_client):
        note = NoteFactory()
        res = admin_client.patch(f"/api/notes/{note.id}/")
        assert res.status_code == 404

    def test_manager_can_update_own_note(self, manager_client, manager_user):
        note = NoteFactory(created_by=manager_user)
        new_data = {
            "title": "New title",
            "text": "New text",
            "contact": ContactFactory().id,
            "deal": DealFactory(assigned_to=manager_user).id,
        }
        res = manager_client.patch(f"/api/notes/{note.id}/", data=new_data, format="json")
        assert res.status_code == 200

        note.refresh_from_db()
        assert new_data["title"] == note.title
        assert new_data["text"] == note.text
        assert new_data["contact"] == note.contact.id
        assert new_data["deal"] == note.deal.id

    def test_manager_can_not_update_other_user_note(self, manager_client):
        note = NoteFactory()
        res = manager_client.patch(f"/api/notes/{note.id}/")
        assert res.status_code == 404

    def test_sales_rep_can_update_own_note(self, sales_rep_client, sales_rep_user):
        note = NoteFactory(created_by=sales_rep_user)
        new_data = {
            "title": "New title",
            "text": "New text",
            "contact": ContactFactory().id,
            "deal": DealFactory(assigned_to=sales_rep_user).id,
        }
        res = sales_rep_client.patch(f"/api/notes/{note.id}/", data=new_data, format="json")
        assert res.status_code == 200

        note.refresh_from_db()
        assert new_data["title"] == note.title
        assert new_data["text"] == note.text
        assert new_data["contact"] == note.contact.id
        assert new_data["deal"] == note.deal.id

    def test_sales_rep_can_not_update_other_user_note(self, sales_rep_client):
        note = NoteFactory()
        res = sales_rep_client.patch(f"/api/notes/{note.id}/")
        assert res.status_code == 404

    def test_update_note_fails_if_deal_does_not_assign_to_user(self, admin_client, admin_user):
        note = NoteFactory(created_by=admin_user)
        deal = DealFactory()
        new_data = {
            "deal": deal.id,
        }
        res = admin_client.patch(f"/api/notes/{note.id}/", data=new_data, format="json")
        assert res.status_code == 400
        note.refresh_from_db()
        assert note.deal != deal

    def test_employee_cannot_update_note(self, employee_client):
        note = NoteFactory()
        res = employee_client.patch(f"/api/notes/{note.id}/")
        assert res.status_code == 403

    # delete
    def test_admin_can_delete_own_note(self, admin_client, admin_user):
        note = NoteFactory(created_by=admin_user)
        res = admin_client.delete(f"/api/notes/{note.id}/")
        assert res.status_code == 204
        assert not Note.objects.filter(id=note.id).exists()

    def test_admin_can_not_delete_other_user_note(self, admin_client):
        note = NoteFactory()
        res = admin_client.delete(f"/api/notes/{note.id}/")
        assert res.status_code == 404
        assert Note.objects.filter(id=note.id).exists()

    def test_manager_can_delete_own_note(self, manager_client, manager_user):
        note = NoteFactory(created_by=manager_user)
        res = manager_client.delete(f"/api/notes/{note.id}/")
        assert res.status_code == 204
        assert not Note.objects.filter(id=note.id).exists()

    def test_manager_can_not_delete_other_user_note(self, manager_client):
        note = NoteFactory()
        res = manager_client.delete(f"/api/notes/{note.id}/")
        assert res.status_code == 404
        assert Note.objects.filter(id=note.id).exists()

    def test_sales_rep_can_delete_own_note(self, sales_rep_client, sales_rep_user):
        note = NoteFactory(created_by=sales_rep_user)
        res = sales_rep_client.delete(f"/api/notes/{note.id}/")
        assert res.status_code == 204
        assert not Note.objects.filter(id=note.id).exists()

    def test_sales_rep_can_not_delete_other_user_note(self, sales_rep_client):
        note = NoteFactory()
        res = sales_rep_client.delete(f"/api/notes/{note.id}/")
        assert res.status_code == 404
        assert Note.objects.filter(id=note.id).exists()

    def test_employee_can_not_delete_note(self, employee_client):
        note = NoteFactory()
        res = employee_client.delete(f"/api/notes/{note.id}/")
        assert res.status_code == 403
        assert Note.objects.filter(id=note.id).exists()

