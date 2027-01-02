import json
import logging
import sqlite3
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple
from app.db.database import get_connection, is_postgres

logger = logging.getLogger(__name__)
from app.schemas.project import (
    BlueprintVersionDetail,
    BlueprintVersionSummary,
    ProjectCreate,
    ProjectDetail,
    ProjectSummary,
    ProjectUpdate,
    RecommendationExecutionSummary,
)


def _is_unique_violation(exc: BaseException) -> bool:
    """Detect SQLite IntegrityError or PostgreSQL UniqueViolation across dialects."""
    if isinstance(exc, sqlite3.IntegrityError):
        return "unique" in str(exc).lower()
    if type(exc).__name__ == "UniqueViolation":
        return True
    msg = str(exc).lower()
    return "unique constraint" in msg or "duplicate key value violates unique constraint" in msg


def strip_redundant_alternative_svgs(floor_plan_data: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """Keep primary floor SVGs and drop duplicated SVGs/arrays on stored plans."""
    if not isinstance(floor_plan_data, dict):
        return floor_plan_data
    import copy
    data = copy.deepcopy(floor_plan_data)
    portfolio = data.get("scheme_portfolio")
    if isinstance(portfolio, dict):
        selected_id = portfolio.get("selected_scheme_id")
        alts = portfolio.get("alternatives") or []
        # Check mirror equality BEFORE mutating `alts` in-place so deep-copied
        # `scheme_alternatives` lists are still deduplicated on write.
        is_mirror = (
            isinstance(data.get("scheme_alternatives"), list)
            and data["scheme_alternatives"] == alts
        )
        for alt in alts:
            if not isinstance(alt, dict):
                continue
            if alt.get("scheme_id") == selected_id:
                continue
            for fl in (alt.get("floors") or []):
                if isinstance(fl, dict):
                    fl["svg_blueprint_cad"] = None
                    fl["svg_blueprint_paper"] = None
        # `scheme_alternatives` mirrors `scheme_portfolio["alternatives"]`;
        # drop the duplicate copy on write and restore it in `_deserialize_floor_plan`.
        if is_mirror:
            data.pop("scheme_alternatives", None)
    return data


def _deserialize_floor_plan(raw: Optional[str]) -> Optional[Dict[str, Any]]:
    data = _deserialize_json(raw)
    if isinstance(data, dict) and "scheme_alternatives" not in data:
        portfolio = data.get("scheme_portfolio")
        if isinstance(portfolio, dict) and isinstance(portfolio.get("alternatives"), list):
            data["scheme_alternatives"] = list(portfolio["alternatives"])
    return data


def _serialize_json(value: Optional[Dict[str, Any]]) -> Optional[str]:
    if value is None:
        return None
    return json.dumps(value, ensure_ascii=False)


def _deserialize_json(raw: Optional[str]) -> Optional[Dict[str, Any]]:
    if not raw:
        return None
    try:
        return json.loads(raw)
    except Exception:
        return None


def _row_to_summary(row) -> ProjectSummary:
    keys = row.keys()
    return ProjectSummary(
        id=row["id"],
        user_id=row["user_id"] if "user_id" in keys else None,
        name=row["name"],
        description=row["description"],
        latitude=row["latitude"],
        longitude=row["longitude"],
        formatted_address=row["formatted_address"],
        building_typology=row["building_typology"],
        floors=row["floors"],
        built_up_area_sqft=row["built_up_area_sqft"],
        composite_score=row["composite_score"],
        total_cost_inr=row["total_cost_inr"],
        is_bookmarked=bool(row["is_bookmarked"]),
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


def _row_to_detail(row) -> ProjectDetail:
    keys = row.keys()
    return ProjectDetail(
        id=row["id"],
        user_id=row["user_id"] if "user_id" in keys else None,
        name=row["name"],
        description=row["description"],
        latitude=row["latitude"],
        longitude=row["longitude"],
        formatted_address=row["formatted_address"],
        building_typology=row["building_typology"],
        floors=row["floors"],
        built_up_area_sqft=row["built_up_area_sqft"],
        composite_score=row["composite_score"],
        total_cost_inr=row["total_cost_inr"],
        is_bookmarked=bool(row["is_bookmarked"]),
        created_at=row["created_at"],
        updated_at=row["updated_at"],
        boundary=_deserialize_json(row["boundary_json"]),
        parameters=_deserialize_json(row["parameters_json"]) or {},
        analysis_summary=_deserialize_json(row["analysis_summary_json"]),
        analysis_data=_deserialize_json(row["analysis_result_json"]),
        floor_plan_data=_deserialize_floor_plan(row["floor_plan_json"]),
        site_vision_data=_deserialize_json(row["site_vision_json"]),
    )


class ProjectRepository:
    """Repository handling project persistence in SQLite with multi-user isolation."""

    @staticmethod
    def get_by_name(
        name: str,
        user_id: Optional[str] = None,
        db_path: Optional[str] = None,
    ) -> Optional[ProjectDetail]:
        with get_connection(db_path) as conn:
            if user_id:
                cursor = conn.execute(
                    "SELECT * FROM projects WHERE LOWER(TRIM(name)) = LOWER(TRIM(?)) AND user_id = ? LIMIT 1",
                    (name.strip(), user_id),
                )
            else:
                cursor = conn.execute(
                    "SELECT * FROM projects WHERE LOWER(TRIM(name)) = LOWER(TRIM(?)) LIMIT 1",
                    (name.strip(),),
                )
            row = cursor.fetchone()
            if not row:
                return None
            return _row_to_detail(row)

    @staticmethod
    def create(
        project: ProjectCreate,
        user_id: Optional[str] = None,
        overwrite: bool = False,
        db_path: Optional[str] = None,
    ) -> ProjectDetail:
        now = datetime.now(timezone.utc).isoformat()

        # Check for existing project with the same name for this user to prevent accidental duplicate saves
        existing = ProjectRepository.get_by_name(project.name, user_id=user_id, db_path=db_path)
        if existing:
            if overwrite:
                updated = ProjectRepository.overwrite(existing.id, project, user_id=user_id, db_path=db_path)
                if updated:
                    return updated
            raise ValueError(f"PROJECT_EXISTS:{existing.id}:{existing.name}")

        proj_id = f"proj_{uuid.uuid4().hex[:12]}"

        # Infer typology, floors, area, score from parameters or analysis if not explicitly provided
        typology = project.building_typology or project.parameters.get("building_typology")
        floors = project.floors or project.parameters.get("floors")
        built_up_area = project.built_up_area_sqft or project.parameters.get("built_up_area_sqft")

        composite_score = project.composite_score
        total_cost_inr = project.total_cost_inr

        if composite_score is None and project.analysis_data:
            composite_score = (
                project.analysis_data.get("overall_suitability_score")
                or project.analysis_data.get("composite_feasibility_score")
            )

        if total_cost_inr is None and project.analysis_data:
            cost_est = project.analysis_data.get("cost_estimate") or {}
            total_cost_inr = (
                cost_est.get("total_estimated_cost_inr")
                or cost_est.get("total_cost_inr")
            )

        try:
            with get_connection(db_path) as conn:
                conn.execute(
                    """
                    INSERT INTO projects (
                        id, user_id, name, description, latitude, longitude, formatted_address,
                        building_typology, floors, built_up_area_sqft, composite_score,
                        total_cost_inr, is_bookmarked, boundary_json, parameters_json,
                        analysis_summary_json, analysis_result_json, floor_plan_json,
                        site_vision_json, created_at, updated_at
                    ) VALUES (
                        ?, ?, ?, ?, ?, ?, ?,
                        ?, ?, ?, ?,
                        ?, ?, ?, ?,
                        ?, ?, ?,
                        ?, ?, ?
                    )
                    """,
                    (
                        proj_id,
                        user_id,
                        project.name.strip(),
                        project.description.strip() if project.description else None,
                        project.latitude,
                        project.longitude,
                        project.formatted_address,
                        typology,
                        floors,
                        built_up_area,
                        composite_score,
                        total_cost_inr,
                        1 if project.is_bookmarked else 0,
                        _serialize_json(project.boundary),
                        _serialize_json(project.parameters),
                        _serialize_json(project.analysis_summary),
                        _serialize_json(project.analysis_data),
                        _serialize_json(strip_redundant_alternative_svgs(project.floor_plan_data)),
                        _serialize_json(project.site_vision_data),
                        now,
                        now,
                    ),
                )
                conn.commit()

                cursor = conn.execute("SELECT * FROM projects WHERE id = ?", (proj_id,))
                row = cursor.fetchone()
                detail = _row_to_detail(row)
        except Exception as exc:
            if _is_unique_violation(exc):
                conflict = ProjectRepository.get_by_name(project.name, user_id=user_id, db_path=db_path)
                conflict_id = conflict.id if conflict else "existing"
                conflict_name = conflict.name if conflict else project.name.strip()
                raise ValueError(f"PROJECT_EXISTS:{conflict_id}:{conflict_name}") from exc
            raise
        if detail.floor_plan_data:
            try:
                BlueprintVersionRepository.create_version(
                    project_id=detail.id,
                    floor_plan_data=detail.floor_plan_data,
                    user_id=user_id,
                    change_trigger="project_save",
                    db_path=db_path,
                    _already_lean=True,
                )
            except Exception:
                logger.exception("Failed to create blueprint version on project_save for project %s", detail.id)
        return detail

    @staticmethod
    def overwrite(
        project_id: str,
        project: ProjectCreate,
        user_id: Optional[str] = None,
        db_path: Optional[str] = None,
    ) -> Optional[ProjectDetail]:
        # First verify the project exists and belongs to this user (IDOR protection)
        current = ProjectRepository.get_by_id(project_id, user_id=user_id, db_path=db_path)
        if not current:
            return None

        # Check if renaming collides with another existing study owned by this user
        existing = ProjectRepository.get_by_name(project.name, user_id=user_id, db_path=db_path)
        if existing and existing.id != project_id:
            raise ValueError(f"PROJECT_EXISTS:{existing.id}:{existing.name}")

        now = datetime.now(timezone.utc).isoformat()
        typology = project.building_typology or project.parameters.get("building_typology")
        floors = project.floors or project.parameters.get("floors")
        built_up_area = project.built_up_area_sqft or project.parameters.get("built_up_area_sqft")
        composite_score = project.composite_score
        total_cost_inr = project.total_cost_inr

        if composite_score is None and project.analysis_data:
            composite_score = (
                project.analysis_data.get("overall_suitability_score")
                or project.analysis_data.get("composite_feasibility_score")
            )

        if total_cost_inr is None and project.analysis_data:
            cost_est = project.analysis_data.get("cost_estimate") or {}
            total_cost_inr = (
                cost_est.get("total_estimated_cost_inr")
                or cost_est.get("total_cost_inr")
            )

        where_clause = "WHERE id = ?"
        params: List[Any] = [
            project.name.strip(),
            project.description.strip() if project.description else None,
            project.latitude,
            project.longitude,
            project.formatted_address,
            typology,
            floors,
            built_up_area,
            composite_score,
            total_cost_inr,
            1 if project.is_bookmarked else 0,
            _serialize_json(project.boundary),
            _serialize_json(project.parameters),
            _serialize_json(project.analysis_summary),
            _serialize_json(project.analysis_data),
            _serialize_json(strip_redundant_alternative_svgs(project.floor_plan_data)),
            _serialize_json(project.site_vision_data),
            now,
            project_id,
        ]

        if user_id:
            where_clause += " AND user_id = ?"
            params.append(user_id)

        update_sql = f"""
            UPDATE projects SET
                name = ?,
                description = ?,
                latitude = ?,
                longitude = ?,
                formatted_address = ?,
                building_typology = ?,
                floors = ?,
                built_up_area_sqft = ?,
                composite_score = ?,
                total_cost_inr = ?,
                is_bookmarked = ?,
                boundary_json = ?,
                parameters_json = ?,
                analysis_summary_json = ?,
                analysis_result_json = ?,
                floor_plan_json = ?,
                site_vision_json = ?,
                updated_at = ?
            {where_clause}
        """

        try:
            with get_connection(db_path) as conn:
                cursor = conn.execute(update_sql, params)
                if cursor.rowcount == 0:
                    return None
                conn.commit()

                cursor = conn.execute("SELECT * FROM projects WHERE id = ?", (project_id,))
                row = cursor.fetchone()
                detail = _row_to_detail(row) if row else None
        except Exception as exc:
            if _is_unique_violation(exc):
                conflict = ProjectRepository.get_by_name(project.name, user_id=user_id, db_path=db_path)
                conflict_id = conflict.id if conflict else "existing"
                conflict_name = conflict.name if conflict else project.name.strip()
                raise ValueError(f"PROJECT_EXISTS:{conflict_id}:{conflict_name}") from exc
            raise
        if detail and detail.floor_plan_data:
            try:
                BlueprintVersionRepository.create_version(
                    project_id=detail.id,
                    floor_plan_data=detail.floor_plan_data,
                    user_id=user_id,
                    change_trigger="project_overwrite",
                    db_path=db_path,
                    _already_lean=True,
                )
            except Exception:
                logger.exception("Failed to create blueprint version on project_overwrite for project %s", detail.id)
        return detail

    @staticmethod
    def get_by_id(
        project_id: str,
        user_id: Optional[str] = None,
        db_path: Optional[str] = None,
    ) -> Optional[ProjectDetail]:
        with get_connection(db_path) as conn:
            if user_id:
                cursor = conn.execute(
                    "SELECT * FROM projects WHERE id = ? AND user_id = ?",
                    (project_id, user_id),
                )
            else:
                cursor = conn.execute("SELECT * FROM projects WHERE id = ?", (project_id,))
            row = cursor.fetchone()
            if not row:
                return None
            return _row_to_detail(row)

    @staticmethod
    def list(
        user_id: Optional[str] = None,
        bookmarked_only: bool = False,
        search: Optional[str] = None,
        limit: int = 50,
        offset: int = 0,
        db_path: Optional[str] = None,
    ) -> Tuple[List[ProjectSummary], int]:
        query_conditions = []
        params: List[Any] = []

        if user_id:
            query_conditions.append("user_id = ?")
            params.append(user_id)

        if bookmarked_only:
            query_conditions.append("is_bookmarked = 1")

        if search and search.strip():
            # Escape LIKE wildcards so search matches literally
            escaped = (
                search.strip()
                .replace("\\", "\\\\")
                .replace("%", "\\%")
                .replace("_", "\\_")
            )
            term = f"%{escaped}%"
            query_conditions.append(
                "(name LIKE ? ESCAPE '\\' OR formatted_address LIKE ? ESCAPE '\\' OR description LIKE ? ESCAPE '\\')"
            )
            params.extend([term, term, term])

        where_clause = f"WHERE {' AND '.join(query_conditions)}" if query_conditions else ""

        count_sql = f"SELECT COUNT(*) AS cnt FROM projects {where_clause}"
        select_sql = f"""
            SELECT id, user_id, name, description, latitude, longitude, formatted_address,
                   building_typology, floors, built_up_area_sqft, composite_score,
                   total_cost_inr, is_bookmarked, created_at, updated_at
            FROM projects
            {where_clause}
            ORDER BY is_bookmarked DESC, updated_at DESC
            LIMIT ? OFFSET ?
        """

        with get_connection(db_path) as conn:
            count_cursor = conn.execute(count_sql, params)
            total = count_cursor.fetchone()["cnt"]

            items_params = list(params) + [max(1, min(100, limit)), max(0, offset)]
            cursor = conn.execute(select_sql, items_params)
            rows = cursor.fetchall()

            return [_row_to_summary(r) for r in rows], total

    @staticmethod
    def update(
        project_id: str,
        patch: ProjectUpdate,
        user_id: Optional[str] = None,
        db_path: Optional[str] = None,
    ) -> Optional[ProjectDetail]:
        updates = []
        params = []

        if patch.name is not None:
            # Check for rename collision within this user's projects
            if user_id:
                existing = ProjectRepository.get_by_name(patch.name, user_id=user_id, db_path=db_path)
                if existing and existing.id != project_id:
                    raise ValueError(f"PROJECT_EXISTS:{existing.id}:{existing.name}")
            updates.append("name = ?")
            params.append(patch.name.strip())

        if patch.description is not None:
            updates.append("description = ?")
            params.append(patch.description.strip())

        if patch.is_bookmarked is not None:
            updates.append("is_bookmarked = ?")
            params.append(1 if patch.is_bookmarked else 0)

        if not updates:
            return ProjectRepository.get_by_id(project_id, user_id=user_id, db_path=db_path)

        now = datetime.now(timezone.utc).isoformat()
        updates.append("updated_at = ?")
        params.append(now)

        params.append(project_id)
        where_clause = "WHERE id = ?"
        if user_id:
            where_clause += " AND user_id = ?"
            params.append(user_id)

        update_sql = f"UPDATE projects SET {', '.join(updates)} {where_clause}"

        try:
            with get_connection(db_path) as conn:
                cursor = conn.execute(update_sql, params)
                if cursor.rowcount == 0:
                    return None
                conn.commit()

                return ProjectRepository.get_by_id(project_id, user_id=user_id, db_path=db_path)
        except Exception as exc:
            if patch.name is not None and _is_unique_violation(exc):
                conflict = ProjectRepository.get_by_name(patch.name, user_id=user_id, db_path=db_path)
                conflict_id = conflict.id if conflict else "existing"
                conflict_name = conflict.name if conflict else patch.name.strip()
                raise ValueError(f"PROJECT_EXISTS:{conflict_id}:{conflict_name}") from exc
            raise

    @staticmethod
    def delete(
        project_id: str,
        user_id: Optional[str] = None,
        db_path: Optional[str] = None,
    ) -> bool:
        with get_connection(db_path) as conn:
            if user_id:
                cursor = conn.execute(
                    "DELETE FROM projects WHERE id = ? AND user_id = ?",
                    (project_id, user_id),
                )
            else:
                cursor = conn.execute("DELETE FROM projects WHERE id = ?", (project_id,))
            conn.commit()
            return cursor.rowcount > 0


def _row_to_version_summary(row) -> BlueprintVersionSummary:
    return BlueprintVersionSummary(
        id=row["id"],
        project_id=row["project_id"],
        version_number=int(row["version_number"]),
        parent_version_id=row["parent_version_id"],
        change_trigger=row["change_trigger"] or "generation",
        plan_hash=row["plan_hash"],
        verdict=row["verdict"],
        validation_gate_status=row["validation_gate_status"],
        notes=row["notes"],
        created_at=row["created_at"],
    )


def _row_to_version_detail(row) -> BlueprintVersionDetail:
    return BlueprintVersionDetail(
        id=row["id"],
        project_id=row["project_id"],
        version_number=int(row["version_number"]),
        parent_version_id=row["parent_version_id"],
        change_trigger=row["change_trigger"] or "generation",
        plan_hash=row["plan_hash"],
        verdict=row["verdict"],
        validation_gate_status=row["validation_gate_status"],
        notes=row["notes"],
        created_at=row["created_at"],
        params_snapshot=_deserialize_json(row["params_snapshot_json"]),
        floor_plan_data=_deserialize_floor_plan(row["floor_plan_json"]) or {},
        site_design_context=_deserialize_json(row["site_design_context_json"]),
        constraint_compliance=_deserialize_json(row["constraint_compliance_json"]),
    )


def _row_to_execution_summary(row) -> RecommendationExecutionSummary:
    return RecommendationExecutionSummary(
        id=row["id"],
        project_id=row["project_id"],
        rec_id=row["rec_id"],
        plan_hash_before=row["plan_hash_before"],
        plan_hash_after=row["plan_hash_after"],
        strategy_id=row["strategy_id"],
        execution_mode=row["execution_mode"],
        status=row["status"],
        before_summary=_deserialize_json(row["before_summary_json"]),
        after_summary=_deserialize_json(row["after_summary_json"]),
        resulting_version_id=row["resulting_version_id"],
        error_message=row["error_message"],
        duration_ms=row["duration_ms"],
        created_at=row["created_at"],
    )


class BlueprintVersionRepository:
    """Immutable blueprint version snapshots & recommendation execution audit trail."""

    @staticmethod
    def create_version(
        project_id: str,
        floor_plan_data: Dict[str, Any],
        *,
        user_id: Optional[str] = None,
        parent_version_id: Optional[str] = None,
        change_trigger: str = "generation",
        plan_hash: Optional[str] = None,
        notes: Optional[str] = None,
        db_path: Optional[str] = None,
        _already_lean: bool = False,
    ) -> BlueprintVersionDetail:
        lean_plan = (floor_plan_data if _already_lean else strip_redundant_alternative_svgs(floor_plan_data)) or {}
        now = datetime.now(timezone.utc).isoformat()
        ver_id = f"bpv_{uuid.uuid4().hex[:12]}"
        params_snapshot = lean_plan.get("params_snapshot")
        qa = lean_plan.get("qa") or {}
        verdict = lean_plan.get("plan_verdict") or (qa.get("plan_verdict") if isinstance(qa, dict) else None)
        gate_status = qa.get("validation_gate_status") if isinstance(qa, dict) else None
        sdc = lean_plan.get("site_design_context")
        compliance = lean_plan.get("constraint_compliance")
        inferred_hash = plan_hash or (lean_plan.get("plan_hash") if isinstance(lean_plan.get("plan_hash"), str) else None)

        lean_json = _serialize_json(lean_plan) or "{}"
        with get_connection(db_path) as conn:
            if not (is_postgres() and not db_path):
                conn.execute("BEGIN IMMEDIATE")
            if user_id:
                if is_postgres() and not db_path:
                    owner_row = conn.execute(
                        "SELECT id FROM projects WHERE id = ? AND user_id = ? FOR UPDATE",
                        (project_id, user_id),
                    ).fetchone()
                else:
                    owner_row = conn.execute(
                        "SELECT id FROM projects WHERE id = ? AND user_id = ?",
                        (project_id, user_id),
                    ).fetchone()
                if not owner_row:
                    raise ValueError(f"Project {project_id} not found for user {user_id}")
            elif is_postgres() and not db_path:
                conn.execute("SELECT id FROM projects WHERE id = ? FOR UPDATE", (project_id,)).fetchone()

            row = conn.execute(
                "SELECT COALESCE(MAX(version_number), 0) AS max_v FROM blueprint_versions WHERE project_id = ?",
                (project_id,),
            ).fetchone()
            next_ver = int(row["max_v"] or 0) + 1 if row else 1
            if parent_version_id is None and next_ver > 1:
                latest_row = conn.execute(
                    "SELECT id FROM blueprint_versions WHERE project_id = ? ORDER BY version_number DESC LIMIT 1",
                    (project_id,),
                ).fetchone()
                parent_version_id = latest_row["id"] if latest_row else None

            conn.execute(
                """
                INSERT INTO blueprint_versions (
                    id, project_id, user_id, version_number, parent_version_id,
                    change_trigger, plan_hash, verdict, validation_gate_status,
                    params_snapshot_json, floor_plan_json, site_design_context_json,
                    constraint_compliance_json, notes, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    ver_id,
                    project_id,
                    user_id,
                    next_ver,
                    parent_version_id,
                    change_trigger,
                    inferred_hash,
                    str(verdict) if verdict is not None else None,
                    str(gate_status) if gate_status is not None else None,
                    _serialize_json(params_snapshot if isinstance(params_snapshot, dict) else None),
                    lean_json,
                    _serialize_json(sdc if isinstance(sdc, dict) else None),
                    _serialize_json(compliance if isinstance(compliance, dict) else None),
                    notes,
                    now,
                ),
            )
            if user_id:
                conn.execute(
                    "UPDATE projects SET floor_plan_json = ?, updated_at = ? WHERE id = ? AND user_id = ?",
                    (lean_json, now, project_id, user_id),
                )
            else:
                conn.execute(
                    "UPDATE projects SET floor_plan_json = ?, updated_at = ? WHERE id = ?",
                    (lean_json, now, project_id),
                )
            conn.commit()
            created = conn.execute("SELECT * FROM blueprint_versions WHERE id = ?", (ver_id,)).fetchone()
            return _row_to_version_detail(created)

    @staticmethod
    def list_versions(
        project_id: str,
        *,
        user_id: Optional[str] = None,
        limit: int = 50,
        db_path: Optional[str] = None,
    ) -> List[BlueprintVersionSummary]:
        with get_connection(db_path) as conn:
            if user_id:
                rows = conn.execute(
                    """
                    SELECT * FROM blueprint_versions
                    WHERE project_id = ? AND user_id = ?
                    ORDER BY version_number DESC LIMIT ?
                    """,
                    (project_id, user_id, max(1, min(200, limit))),
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT * FROM blueprint_versions
                    WHERE project_id = ?
                    ORDER BY version_number DESC LIMIT ?
                    """,
                    (project_id, max(1, min(200, limit))),
                ).fetchall()
            return [_row_to_version_summary(r) for r in rows]

    @staticmethod
    def get_version(
        project_id: str,
        version_id: str,
        *,
        user_id: Optional[str] = None,
        db_path: Optional[str] = None,
    ) -> Optional[BlueprintVersionDetail]:
        with get_connection(db_path) as conn:
            if user_id:
                row = conn.execute(
                    "SELECT * FROM blueprint_versions WHERE id = ? AND project_id = ? AND user_id = ?",
                    (version_id, project_id, user_id),
                ).fetchone()
            else:
                row = conn.execute(
                    "SELECT * FROM blueprint_versions WHERE id = ? AND project_id = ?",
                    (version_id, project_id),
                ).fetchone()
            return _row_to_version_detail(row) if row else None

    @staticmethod
    def restore_version(
        project_id: str,
        version_id: str,
        *,
        user_id: Optional[str] = None,
        db_path: Optional[str] = None,
    ) -> Optional[BlueprintVersionDetail]:
        target = BlueprintVersionRepository.get_version(
            project_id, version_id, user_id=user_id, db_path=db_path
        )
        if not target:
            return None
        return BlueprintVersionRepository.create_version(
            project_id=project_id,
            floor_plan_data=target.floor_plan_data,
            user_id=user_id,
            parent_version_id=target.id,
            change_trigger="restore",
            plan_hash=target.plan_hash,
            notes=f"Restored from version v{target.version_number} ({target.id})",
            db_path=db_path,
        )

    @staticmethod
    def record_execution(
        *,
        rec_id: str,
        execution_mode: str,
        status: str,
        project_id: Optional[str] = None,
        user_id: Optional[str] = None,
        plan_hash_before: Optional[str] = None,
        plan_hash_after: Optional[str] = None,
        strategy_id: Optional[str] = None,
        before_summary: Optional[Dict[str, Any]] = None,
        after_summary: Optional[Dict[str, Any]] = None,
        resulting_version_id: Optional[str] = None,
        error_message: Optional[str] = None,
        duration_ms: Optional[float] = None,
        db_path: Optional[str] = None,
    ) -> RecommendationExecutionSummary:
        now = datetime.now(timezone.utc).isoformat()
        exec_id = f"rex_{uuid.uuid4().hex[:12]}"
        with get_connection(db_path) as conn:
            conn.execute(
                """
                INSERT INTO recommendation_executions (
                    id, project_id, user_id, rec_id, plan_hash_before, plan_hash_after,
                    strategy_id, execution_mode, status, before_summary_json, after_summary_json,
                    resulting_version_id, error_message, duration_ms, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    exec_id,
                    project_id,
                    user_id,
                    rec_id,
                    plan_hash_before,
                    plan_hash_after,
                    strategy_id,
                    execution_mode,
                    status,
                    _serialize_json(before_summary),
                    _serialize_json(after_summary),
                    resulting_version_id,
                    error_message,
                    duration_ms,
                    now,
                ),
            )
            conn.commit()
            row = conn.execute("SELECT * FROM recommendation_executions WHERE id = ?", (exec_id,)).fetchone()
            return _row_to_execution_summary(row)

    @staticmethod
    def list_executions(
        project_id: str,
        *,
        user_id: Optional[str] = None,
        limit: int = 50,
        db_path: Optional[str] = None,
    ) -> List[RecommendationExecutionSummary]:
        with get_connection(db_path) as conn:
            if user_id:
                rows = conn.execute(
                    """
                    SELECT * FROM recommendation_executions
                    WHERE project_id = ? AND user_id = ?
                    ORDER BY created_at DESC LIMIT ?
                    """,
                    (project_id, user_id, max(1, min(200, limit))),
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT * FROM recommendation_executions
                    WHERE project_id = ?
                    ORDER BY created_at DESC LIMIT ?
                    """,
                    (project_id, max(1, min(200, limit))),
                ).fetchall()
            return [_row_to_execution_summary(r) for r in rows]
