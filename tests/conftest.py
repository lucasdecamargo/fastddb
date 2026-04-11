"""
Test configuration and fixtures for FastDDB.

Uses a local DynamoDB instance running on localhost:8000 (e.g., via NoSQL Workbench).
Sets up fastddb bindings and a Repository instance for testing the framework API.
Initializes tables before each test and tears them down after.
"""

import uuid
from datetime import datetime
from typing import Any

import boto3
import pytest
from pydantic import BaseModel, Field

import fastddb
from fastddb.meta import Meta

# ============================================================================
# Pydantic Domain Models for Project Management
# ============================================================================


class User(BaseModel):
    """A user that can be assigned to issues and added as a project member."""

    user_id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    name: str
    email: str
    created_at: datetime = Field(default_factory=datetime.utcnow)


class Project(BaseModel):
    """Root aggregate: a project that contains epics, issues, and members."""

    project_id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    name: str
    description: str = ""
    created_at: datetime = Field(default_factory=datetime.utcnow)
    updated_at: datetime = Field(default_factory=datetime.utcnow)


class Epic(BaseModel):
    """Child attribute of Project: groups related work."""

    epic_id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    project_id: str  # FK to parent
    name: str
    description: str = ""
    created_at: datetime = Field(default_factory=datetime.utcnow)


class Issue(BaseModel):
    """Child attribute of Epic: tracked work items."""

    issue_id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    project_id: str  # FK to root Project (for partitioning)
    epic_id: str  # FK to parent Epic
    title: str
    description: str = ""
    assignee_id: str | None = None  # FK to User (cross-partition)
    status: str = "open"  # open, in_progress, closed
    created_at: datetime = Field(default_factory=datetime.utcnow)


class Comment(BaseModel):
    """Child attribute of Issue: discussion thread."""

    comment_id: str | None = None  # Will be set to created_at for SK
    issue_id: str  # FK to parent Issue
    project_id: str  # FK to root Project (for partitioning)
    author_id: str  # FK to User (cross-partition)
    body: str
    created_at: datetime = Field(default_factory=datetime.utcnow)


class ProjectMember(BaseModel):
    """Child attribute of Project: team roster."""

    project_id: str  # FK to parent
    user_id: str  # FK to User (cross-partition)
    role: str = "member"  # member, lead, admin
    joined_at: datetime = Field(default_factory=datetime.utcnow)


# ============================================================================
# FastDDB Model Bindings
# ============================================================================
# Register models with fastddb using the bind_* factories.
# These populate the global registry, which is used by Repository.


project_binding = fastddb.bind_object(
    Project,
    table="projects",
    pk=["project_id"],
    sk=[Meta.OBJECT_CLASS],
)

epic_binding = fastddb.bind_attribute(
    Epic,
    parent=Project,
    sk=[Meta.OBJECT_CLASS, "epic_id"],
)

issue_binding = fastddb.bind_attribute(
    Issue,
    parent=Epic,
    sk=[Meta.OBJECT_CLASS, "issue_id"],
)

comment_binding = fastddb.bind_attribute(
    Comment,
    parent=Issue,
    sk=[Meta.OBJECT_CLASS],
)

project_member_binding = fastddb.bind_attribute(
    ProjectMember,
    parent=Project,
    sk=[Meta.OBJECT_CLASS, "user_id"],
)

user_binding = fastddb.bind_object(
    User,
    table="users",
    pk=["user_id"],
    sk=[Meta.OBJECT_CLASS],
)


# ============================================================================
# DynamoDB Client Fixture
# ============================================================================


@pytest.fixture(scope="session")
def dynamodb_endpoint_url() -> str:
    """Local DynamoDB endpoint (NoSQL Workbench or `dynamodb-local`)."""
    return "http://localhost:8000"


@pytest.fixture(scope="session")
def ddb_resource(dynamodb_endpoint_url: str) -> Any:
    """
    Boto3 DynamoDB resource pointing to local instance.

    Yields the resource, then cleans up all tables after test.
    """
    resource = boto3.resource(
        "dynamodb",
        endpoint_url=dynamodb_endpoint_url,
        region_name="us-east-1",
        aws_access_key_id="test",
        aws_secret_access_key="test",
    )

    yield resource

    # Cleanup: delete all tables
    for table in resource.tables.all():
        table.delete()


@pytest.fixture
def ddb_client(ddb_resource: Any) -> Any:
    """
    Boto3 DynamoDB low-level client pointing to local instance.

    Uses the same endpoint as ddb_resource.
    """
    return boto3.client(
        "dynamodb",
        endpoint_url="http://localhost:8000",
        region_name="us-east-1",
        aws_access_key_id="test",
        aws_secret_access_key="test",
    )


# ============================================================================
# Table Initialization Fixtures
# ============================================================================


@pytest.fixture
def projects_table(ddb_resource: Any) -> Any:
    """
    Create and return the 'projects' table for UC-1, UC-3, UC-4, UC-5, UC-6.

    Schema:
    - PK: pk (String) — {ObjectClass}#{project_id}#
    - SK: sk (String) — {ObjectClass}#{...}#

    Allows storing Project, Epic, Issue, Comment, ProjectMember in same partition.
    """
    table_name = "projects"
    table = ddb_resource.create_table(
        TableName=table_name,
        KeySchema=[
            {"AttributeName": "pk", "KeyType": "HASH"},
            {"AttributeName": "sk", "KeyType": "RANGE"},
        ],
        AttributeDefinitions=[
            {"AttributeName": "pk", "AttributeType": "S"},
            {"AttributeName": "sk", "AttributeType": "S"},
        ],
        BillingMode="PAY_PER_REQUEST",
    )
    table.wait_until_exists()
    yield table
    table.delete()


@pytest.fixture
def users_table(ddb_resource: Any) -> Any:
    """
    Create and return the 'users' table for cross-partition User resolution.

    Schema:
    - PK: pk (String) — {ObjectClass}#{user_id}#
    - SK: sk (String) — {ObjectClass}#
    """
    table_name = "users"
    table = ddb_resource.create_table(
        TableName=table_name,
        KeySchema=[
            {"AttributeName": "pk", "KeyType": "HASH"},
            {"AttributeName": "sk", "KeyType": "RANGE"},
        ],
        AttributeDefinitions=[
            {"AttributeName": "pk", "AttributeType": "S"},
            {"AttributeName": "sk", "AttributeType": "S"},
        ],
        BillingMode="PAY_PER_REQUEST",
    )
    table.wait_until_exists()
    yield table
    table.delete()


# ============================================================================
# Repository Fixture
# ============================================================================


@pytest.fixture
def repo(ddb_client: Any, projects_table: Any, users_table: Any) -> fastddb.Repository:
    """
    Create a fastddb Repository instance pointing to local DynamoDB.

    The ddb_client is a low-level boto3 client. Repository will use it to
    interact with the tables created by projects_table and users_table fixtures.

    Models are already bound via bind_object/bind_attribute at module level.
    """
    return fastddb.Repository(ddb_client)


# ============================================================================
# Sample Data Fixtures
# ============================================================================


@pytest.fixture
def sample_user() -> User:
    """A sample User for cross-partition resolution tests."""
    return User(
        user_id="user-alice",
        name="Alice",
        email="alice@example.com",
    )


@pytest.fixture
def sample_project() -> Project:
    """A sample Project root aggregate."""
    return Project(
        project_id="proj-acme",
        name="ACME Corp Infrastructure",
        description="Core infrastructure modernization",
    )


@pytest.fixture
def sample_epic(sample_project: Project) -> Epic:
    """A sample Epic under the sample Project."""
    return Epic(
        epic_id="epic-auth",
        project_id=sample_project.project_id,
        name="Authentication Overhaul",
        description="Migrate from custom auth to OAuth2",
    )


@pytest.fixture
def sample_issue(
    sample_project: Project, sample_epic: Epic, sample_user: User
) -> Issue:
    """A sample Issue under the sample Epic."""
    return Issue(
        issue_id="issue-123",
        project_id=sample_project.project_id,
        epic_id=sample_epic.epic_id,
        title="Implement OAuth2 provider integration",
        description="Add support for GitHub, Google, Microsoft",
        assignee_id=sample_user.user_id,
        status="in_progress",
    )


@pytest.fixture
def sample_comment(
    sample_project: Project, sample_issue: Issue, sample_user: User
) -> Comment:
    """A sample Comment under the sample Issue."""
    return Comment(
        comment_id=None,  # Will be set to created_at
        issue_id=sample_issue.issue_id,
        project_id=sample_project.project_id,
        author_id=sample_user.user_id,
        body="This is blocking the mobile team's release.",
    )


@pytest.fixture
def sample_project_member(sample_project: Project, sample_user: User) -> ProjectMember:
    """A sample ProjectMember for the sample Project."""
    return ProjectMember(
        project_id=sample_project.project_id,
        user_id=sample_user.user_id,
        role="lead",
    )
