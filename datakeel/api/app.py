# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Assemble domain routers and the bundled local application."""

from fastapi import Depends, FastAPI
from fastapi.staticfiles import StaticFiles

from datakeel import __version__
from datakeel.api.errors import register_errors
from datakeel.api.identity_access import authorize_http_mutation
from datakeel.api.routes import (
    actions,
    agent,
    annotation_qa,
    ask,
    catalog,
    custom_operators,
    data_assets,
    datasets,
    datasheets,
    delivery,
    evidence,
    governance,
    governance_insights,
    harness,
    intents,
    kg,
    knowledge_workbench,
    lineage,
    llm_data,
    memories,
    metadata_imports,
    ontology,
    openlineage,
    production,
    quality_rules,
    releases,
    research_audits,
    search,
    standards,
    standards_reporting,
    system,
    tasks,
    training,
    uploads,
    workflow_runs,
)
from datakeel.core.logging import warn_unsafe_subprocess
from datakeel.persistence.canonical import canonical_schema
from datakeel.persistence.legacy import schema_contributions
from datakeel.routing.config import load_config
from datakeel.runtime.workflow_service import recover_runs
from datakeel.storage.database import Database
from datakeel.versioning import require_current


def create_app(db: Database | None = None, *, run_migrations: bool = True) -> FastAPI:
    """Check SQLite or initialize PostgreSQL unless the caller explicitly reuses a store."""
    database = db or Database()
    warn_unsafe_subprocess()
    if run_migrations:
        if database.sqlite:
            require_current(database)
        else:
            database.migrate(schema_contributions(), canonical=canonical_schema())
    load_config()
    recover_runs(database)
    app = FastAPI(
        title="Datakeel",
        version=__version__,
        docs_url="/api/docs",
        openapi_url="/api/openapi.json",
        dependencies=[Depends(authorize_http_mutation)],
    )
    app.state.db = database
    register_errors(app)
    for router in (
        system.router,
        datasets.router,
        training.router,
        delivery.router,
        releases.router,
        uploads.router,
        data_assets.router,
        annotation_qa.router,
        datasheets.router,
        llm_data.router,
        catalog.router,
        custom_operators.router,
        standards.router,
        standards_reporting.router,
        metadata_imports.router,
        openlineage.router,
        production.router,
        ask.router,
        evidence.router,
        kg.router,
        knowledge_workbench.router,
        tasks.router,
        lineage.router,
        governance.router,
        ontology.router,
        quality_rules.router,
        search.router,
        actions.router,
        intents.router,
        agent.router,
        memories.router,
        harness.router,
        governance_insights.router,
        workflow_runs.router,
    ):
        app.include_router(router)
    app.mount("/api/audits", research_audits.create_audit_app())
    if system.STATIC_DIRECTORY.is_dir():
        app.mount("/", StaticFiles(directory=system.STATIC_DIRECTORY, html=True), name="web")
    return app
