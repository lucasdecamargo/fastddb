"""
UC-2: Register an Epic (child Attribute of Project) with parent-check enforcement.

Tests that writing a child Attribute when the parent Object does not exist raises
ParentNotFoundError. By default, skip_parent_check=False, so parent-check is ON.

Cost: 2 API calls (TransactWriteItems with ConditionCheck + Put).
"""

import pytest

import fastddb
from tests.conftest import Epic, Project


class TestChildAttributeParentCheck:
    """Test suite for UC-2: child Attribute with parent-check enforcement."""

    def test_put_epic_succeeds_when_parent_exists(
        self,
        repo: fastddb.Repository,
        sample_project: Project,
        sample_epic: Epic,
    ) -> None:
        """
        Put an Epic when its parent Project exists.

        Expected behavior:
        - repo.put(sample_project) first
        - repo.put(sample_epic) triggers TransactWriteItems with:
          - ConditionCheck on Project pk/sk (attribute_exists)
          - Put on Epic pk/sk
        - Both succeed atomically
        - Cost: 2 WCU (ConditionCheck + Put)
        """
        repo.put(sample_project)
        repo.put(sample_epic)

        retrieved_epic = repo.get(sample_epic)
        assert retrieved_epic is not None
        assert retrieved_epic.epic_id == sample_epic.epic_id
        assert retrieved_epic.name == sample_epic.name

        retrieved_project = repo.get(sample_project)
        assert retrieved_project is not None
        assert retrieved_project.project_id == sample_project.project_id

    def test_put_epic_fails_when_parent_not_exists(
        self,
        repo: fastddb.Repository,
        sample_epic: Epic,
    ) -> None:
        """
        Put an Epic when its parent Project does not exist.

        Expected behavior:
        - Project is NOT in table
        - repo.put(sample_epic) triggers TransactWriteItems
        - ConditionCheck on Project fails (attribute_not_exists)
        - Put on Epic is rolled back (atomic failure)
        - Raises ParentNotFoundError
        - Table contains no Epic
        """
        with pytest.raises(fastddb.ParentNotFoundError):
            repo.put(sample_epic)

        assert repo.get(sample_epic) is None

    def test_put_epic_after_parent_deleted(
        self,
        repo: fastddb.Repository,
        sample_project: Project,
        sample_epic: Epic,
    ) -> None:
        """
        Put an Epic fails if parent is deleted after initial check.

        Expected behavior:
        - repo.put(sample_project) and repo.put(sample_epic) succeed
        - repo.delete(sample_project)
        - Try to put another Epic under same project_id
        - Fails with ParentNotFoundError
        """
        repo.put(sample_project)
        repo.put(sample_epic)
        repo.delete(sample_project)

        second_epic = Epic(
            epic_id="epic-backend",
            project_id=sample_project.project_id,
            name="Backend Rewrite",
        )
        with pytest.raises(fastddb.ParentNotFoundError):
            repo.put(second_epic)

    def test_update_epic_requires_parent_exists(
        self,
        repo: fastddb.Repository,
        sample_project: Project,
        sample_epic: Epic,
    ) -> None:
        """
        Update an Epic also enforces parent-check (same TransactWriteItems pattern).

        Expected behavior:
        - repo.put(sample_project) and repo.put(sample_epic)
        - repo.delete(sample_project)
        - Modify sample_epic.name
        - repo.update(sample_epic) fails with ParentNotFoundError
        - Epic.name is unchanged
        """
        # TODO: Implement
        # 1. repo.put(sample_project)
        # 2. repo.put(sample_epic)
        # 3. repo.delete(sample_project)
        # 4. sample_epic.name = "Updated"
        # 5. With pytest.raises(fastddb.ParentNotFoundError):
        #    repo.update(sample_epic)
        # 6. Verify Epic.name is still original value
        pass

    def test_transact_put_epic_and_project_together(
        self,
        repo: fastddb.Repository,
        sample_project: Project,
        sample_epic: Epic,
    ) -> None:
        """
        Put Epic and its parent Project in the same transaction.

        Expected behavior:
        - In repo.transaction() block:
          - repo.put(sample_project)
          - repo.put(sample_epic)
        - Parent-check deduplication: implicit ConditionCheck on Project is omitted
          because Project is also being Put in the same transaction
        - Both succeed atomically
        - Cost: 2 WCU (Put Project + Put Epic), not 3 WCU
        """
        # TODO: Implement
        # 1. with repo.transaction() as txn:
        #    - repo.put(sample_project)
        #    - repo.put(sample_epic)
        # 2. Verify both are in table
        # 3. Verify only 2 writes were issued (no redundant ConditionCheck)
        pass

    def test_delete_epic(
        self,
        repo: fastddb.Repository,
        sample_project: Project,
        sample_epic: Epic,
    ) -> None:
        """
        Delete an Epic (no parent-check on delete).

        Expected behavior:
        - repo.put(sample_project) and repo.put(sample_epic)
        - repo.delete(sample_epic) (unconditional, no parent-check)
        - repo.get(Epic, ...) returns None
        - Project still exists
        """
        # TODO: Implement
        # 1. repo.put(sample_project)
        # 2. repo.put(sample_epic)
        # 3. repo.delete(sample_epic)
        # 4. Verify Epic is gone
        # 5. Verify Project still exists
        pass
