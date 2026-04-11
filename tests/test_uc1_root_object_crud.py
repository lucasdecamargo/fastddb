"""
UC-1: Register a Project (root Object) and do single-item CRUD.

Tests basic Repository operations on a root Object:
- put: unconditional write
- get: fetch single item
- create: conditional write (attribute_not_exists)
- update: conditional write (attribute_exists)
- delete: unconditional delete

Cost: 1 API call per operation.
"""

import pytest

import fastddb
from tests.conftest import Project


class TestRootObjectCRUD:
    """Test suite for UC-1: single-item CRUD on a root Object via Repository."""

    def test_put_project(
        self,
        repo: fastddb.Repository,
        sample_project: Project,
    ) -> None:
        """
        Put a Project item to DynamoDB via repo.put().

        Expected behavior:
        - repo.put(sample_project) writes the item
        - Item is stored with framework-managed pk/sk
        - No condition check (unconditional write)
        - Cost: 1 WCU (PutItem)
        """
        repo.put(sample_project)

    def test_get_project(
        self,
        repo: fastddb.Repository,
        sample_project: Project,
    ) -> None:
        """
        Get a Project item by key via repo.get().

        Expected behavior:
        - repo.put(sample_project) first
        - repo.get(Project, project_id=sample_project.project_id) retrieves it
        - Returns a Project instance with matching fields
        - Returns None if not found
        - Cost: 1 RCU (GetItem)
        """
        # 1. repo.put(sample_project)
        # 2. retrieved = repo.get(Project, project_id=sample_project.project_id)
        # 3. Assert retrieved is not None
        # 4. Assert retrieved.project_id == sample_project.project_id
        # 5. Assert retrieved.name == sample_project.name
        # 6. Assert retrieved.description == sample_project.description
        repo.put(sample_project)
        retrieved = repo.get(Project, project_id=sample_project.project_id)

        assert retrieved is not None
        assert retrieved.project_id == sample_project.project_id
        assert retrieved.name == sample_project.name
        assert retrieved.description == sample_project.description

    def test_get_nonexistent_project_returns_none(
        self,
        repo: fastddb.Repository,
    ) -> None:
        """
        repo.get() returns None for non-existent item.

        Expected behavior:
        - No item in table
        - repo.get(Project, project_id="nonexistent")
        - Returns None (not exception)
        """
        # 1. Assert table is empty (don't put anything)
        # 2. result = repo.get(Project, project_id="nonexistent")
        # 3. Assert result is None
        assert repo.get(Project, project_id="nonexistent") is None

    def test_create_project_succeeds(
        self,
        repo: fastddb.Repository,
        sample_project: Project,
    ) -> None:
        """
        Create (conditional put with attribute_not_exists) succeeds for new item.

        Expected behavior:
        - No item at project_id key
        - repo.create(sample_project) writes it
        - Item is now readable via get
        - Cost: 1 WCU (PutItem with condition)
        """
        assert repo.get(Project, project_id=sample_project.project_id) is None

        repo.create(sample_project)

        retrieved = repo.get(Project, project_id=sample_project.project_id)
        assert retrieved is not None
        assert retrieved.project_id == sample_project.project_id
        assert retrieved.name == sample_project.name
        assert retrieved.description == sample_project.description

    def test_create_project_fails_if_exists(
        self,
        repo: fastddb.Repository,
        sample_project: Project,
    ) -> None:
        """
        Create fails if item already exists (ItemAlreadyExistsError).

        Expected behavior:
        - First create succeeds
        - Second create with same key raises ItemAlreadyExistsError
        - No partial write occurs
        - Cost: 1 WCU (PutItem with condition check that fails)
        """
        repo.create(sample_project)

        with pytest.raises(fastddb.ItemAlreadyExistsError):
            repo.create(sample_project)

        retrieved = repo.get(Project, project_id=sample_project.project_id)
        assert retrieved is not None
        assert retrieved.project_id == sample_project.project_id

    def test_update_project_succeeds(
        self,
        repo: fastddb.Repository,
        sample_project: Project,
    ) -> None:
        """
        Update (conditional put with attribute_exists) succeeds if item exists.

        Expected behavior:
        - Put item first
        - Modify a field (e.g., sample_project.name)
        - repo.update(sample_project) writes it
        - Get returns the modified item
        - Cost: 1 WCU (PutItem with attribute_exists condition)
        """
        # TODO: Implement
        # 1. repo.put(sample_project) — write initial item
        # 2. sample_project.name = "Updated Project Name"
        # 3. repo.update(sample_project)
        # 4. Assert update succeeds
        # 5. retrieved = repo.get(Project, project_id=sample_project.project_id)
        # 6. Assert retrieved.name == "Updated Project Name"
        pass

    def test_update_project_fails_if_not_exists(
        self,
        repo: fastddb.Repository,
        sample_project: Project,
    ) -> None:
        """
        Update fails if item does not exist (ItemNotFoundError).

        Expected behavior:
        - No item at project_id key
        - repo.update(sample_project) raises ItemNotFoundError
        - Table remains empty
        - Cost: 1 RCU (condition check fails)
        """
        # TODO: Implement
        # 1. Assert sample_project does not exist
        # 2. With pytest.raises(fastddb.ItemNotFoundError):
        #    repo.update(sample_project)
        # 3. Assert table is still empty
        pass

    def test_delete_project(
        self,
        repo: fastddb.Repository,
        sample_project: Project,
    ) -> None:
        """
        Delete a Project item (unconditional).

        Expected behavior:
        - Put item first
        - repo.delete(sample_project) removes it
        - Get returns None
        - Cost: 1 WCU (DeleteItem)
        """
        repo.put(sample_project)
        repo.delete(sample_project)
        assert repo.get(Project, project_id=sample_project.project_id) is None

    def test_delete_project_idempotent(
        self,
        repo: fastddb.Repository,
        sample_project: Project,
    ) -> None:
        """
        Delete is idempotent — deleting non-existent item does not raise.

        Expected behavior:
        - No item in table
        - repo.delete(sample_project) does not raise
        - Table remains empty
        """
        assert repo.get(Project, project_id=sample_project.project_id) is None
        repo.delete(sample_project)
        assert repo.get(Project, project_id=sample_project.project_id) is None

    def test_delete_project_by_key(
        self,
        repo: fastddb.Repository,
        sample_project: Project,
    ) -> None:
        """
        Delete a Project item by type + key fields, without fetching the instance.

        Expected behavior:
        - Put item first
        - repo.delete(Project, project_id=...) removes it
        - Get returns None
        - Cost: 1 WCU (DeleteItem)
        """
        repo.put(sample_project)
        repo.delete(Project, project_id=sample_project.project_id)
        assert repo.get(Project, project_id=sample_project.project_id) is None
