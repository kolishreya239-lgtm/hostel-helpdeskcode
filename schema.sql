-- Hostel Helpdesk PostgreSQL / Supabase Schema & Security Policies
-- Apply this schema in Supabase SQL Editor or via psql when deploying with PostgreSQL.
-- Note: For local SQLite development, `python -m app.cli init-db` creates equivalent tables via SQLAlchemy.

CREATE TABLE IF NOT EXISTS users (
    id SERIAL PRIMARY KEY,
    full_name VARCHAR(120) NOT NULL,
    email VARCHAR(255) NOT NULL UNIQUE,
    password_hash VARCHAR(255) NOT NULL,
    role VARCHAR(20) NOT NULL DEFAULT 'student' CHECK (role IN ('student', 'staff')),
    hostel_block VARCHAR(50),
    room_number VARCHAR(30),
    staff_title VARCHAR(80),
    is_demo BOOLEAN NOT NULL DEFAULT FALSE,
    created_at TIMESTAMP WITHOUT TIME ZONE NOT NULL DEFAULT (NOW() AT TIME ZONE 'UTC')
);

CREATE INDEX IF NOT EXISTS idx_users_email ON users (email);
CREATE INDEX IF NOT EXISTS idx_users_role ON users (role);

CREATE TABLE IF NOT EXISTS maintenance_requests (
    id SERIAL PRIMARY KEY,
    tracking_number VARCHAR(32) NOT NULL UNIQUE,
    student_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    assigned_staff_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    assigned_note VARCHAR(120),
    title VARCHAR(180) NOT NULL,
    description TEXT NOT NULL,
    category VARCHAR(40) NOT NULL CHECK (
        category IN ('plumbing', 'electrical', 'Wi-Fi', 'cleaning', 'furniture', 'safety', 'other')
    ),
    hostel_block VARCHAR(50) NOT NULL,
    room_number VARCHAR(30) NOT NULL,
    urgency VARCHAR(20) NOT NULL DEFAULT 'medium' CHECK (urgency IN ('low', 'medium', 'high')),
    status VARCHAR(32) NOT NULL DEFAULT 'New' CHECK (
        status IN ('New', 'Acknowledged', 'In Progress', 'Waiting for Parts', 'Resolved')
    ),
    photo_filename VARCHAR(255),
    is_demo BOOLEAN NOT NULL DEFAULT FALSE,
    first_responded_at TIMESTAMP WITHOUT TIME ZONE,
    resolved_at TIMESTAMP WITHOUT TIME ZONE,
    created_at TIMESTAMP WITHOUT TIME ZONE NOT NULL DEFAULT (NOW() AT TIME ZONE 'UTC'),
    updated_at TIMESTAMP WITHOUT TIME ZONE NOT NULL DEFAULT (NOW() AT TIME ZONE 'UTC')
);

CREATE INDEX IF NOT EXISTS idx_requests_student_id ON maintenance_requests (student_id);
CREATE INDEX IF NOT EXISTS idx_requests_status ON maintenance_requests (status);
CREATE INDEX IF NOT EXISTS idx_requests_category ON maintenance_requests (category);
CREATE INDEX IF NOT EXISTS idx_requests_urgency ON maintenance_requests (urgency);
CREATE INDEX IF NOT EXISTS idx_requests_tracking ON maintenance_requests (tracking_number);

CREATE TABLE IF NOT EXISTS request_updates (
    id SERIAL PRIMARY KEY,
    request_id INTEGER NOT NULL REFERENCES maintenance_requests(id) ON DELETE CASCADE,
    author_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    author_role VARCHAR(20) NOT NULL CHECK (author_role IN ('student', 'staff')),
    body TEXT NOT NULL,
    is_internal BOOLEAN NOT NULL DEFAULT FALSE,
    created_at TIMESTAMP WITHOUT TIME ZONE NOT NULL DEFAULT (NOW() AT TIME ZONE 'UTC')
);

CREATE INDEX IF NOT EXISTS idx_updates_request_id ON request_updates (request_id);

CREATE TABLE IF NOT EXISTS request_events (
    id SERIAL PRIMARY KEY,
    request_id INTEGER NOT NULL REFERENCES maintenance_requests(id) ON DELETE CASCADE,
    actor_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    actor_name VARCHAR(120) NOT NULL,
    actor_role VARCHAR(20) NOT NULL,
    event_type VARCHAR(40) NOT NULL,
    summary TEXT NOT NULL,
    details TEXT,
    is_internal BOOLEAN NOT NULL DEFAULT FALSE,
    created_at TIMESTAMP WITHOUT TIME ZONE NOT NULL DEFAULT (NOW() AT TIME ZONE 'UTC')
);

CREATE INDEX IF NOT EXISTS idx_events_request_id ON request_events (request_id);

-- =============================================================================
-- Row-Level Security (RLS) Policies for Supabase / PostgreSQL
-- If accessing tables directly via Supabase PostgREST with JWT claims
-- (`auth.uid()` or custom `app.user_id` / `app.user_role` session settings),
-- these policies enforce privacy at the database engine layer in addition to
-- the Flask backend's RBAC checks.
-- =============================================================================

ALTER TABLE users ENABLE ROW LEVEL SECURITY;
ALTER TABLE maintenance_requests ENABLE ROW LEVEL SECURITY;
ALTER TABLE request_updates ENABLE ROW LEVEL SECURITY;
ALTER TABLE request_events ENABLE ROW LEVEL SECURITY;

-- Helper function to read role from transaction-local config (set by backend) or JWT
CREATE OR REPLACE FUNCTION current_app_user_id() RETURNS INTEGER AS $$
    SELECT NULLIF(current_setting('app.current_user_id', true), '')::INTEGER;
$$ LANGUAGE SQL STABLE;

CREATE OR REPLACE FUNCTION current_app_user_role() RETURNS TEXT AS $$
    SELECT COALESCE(NULLIF(current_setting('app.current_user_role', true), ''), 'anonymous');
$$ LANGUAGE SQL STABLE;

-- Users: users can view their own record; staff can view student records
DROP POLICY IF EXISTS users_select_policy ON users;
CREATE POLICY users_select_policy ON users
    FOR SELECT
    USING (
        id = current_app_user_id()
        OR current_app_user_role() = 'staff'
    );

-- Maintenance Requests: students see/create/update only their own; staff see/manage all
DROP POLICY IF EXISTS requests_student_select ON maintenance_requests;
CREATE POLICY requests_student_select ON maintenance_requests
    FOR SELECT
    USING (
        student_id = current_app_user_id()
        OR current_app_user_role() = 'staff'
    );

DROP POLICY IF EXISTS requests_student_insert ON maintenance_requests;
CREATE POLICY requests_student_insert ON maintenance_requests
    FOR INSERT
    WITH CHECK (
        student_id = current_app_user_id()
        AND current_app_user_role() = 'student'
    );

DROP POLICY IF EXISTS requests_staff_update ON maintenance_requests;
CREATE POLICY requests_staff_update ON maintenance_requests
    FOR UPDATE
    USING (current_app_user_role() = 'staff');

-- Request Updates: students see only non-internal updates on their own requests; staff see all
DROP POLICY IF EXISTS updates_select_policy ON request_updates;
CREATE POLICY updates_select_policy ON request_updates
    FOR SELECT
    USING (
        current_app_user_role() = 'staff'
        OR (
            is_internal = FALSE
            AND EXISTS (
                SELECT 1 FROM maintenance_requests r
                WHERE r.id = request_updates.request_id
                  AND r.student_id = current_app_user_id()
            )
        )
    );

DROP POLICY IF EXISTS updates_insert_policy ON request_updates;
CREATE POLICY updates_insert_policy ON request_updates
    FOR INSERT
    WITH CHECK (
        current_app_user_role() = 'staff'
        OR (
            is_internal = FALSE
            AND author_id = current_app_user_id()
            AND EXISTS (
                SELECT 1 FROM maintenance_requests r
                WHERE r.id = request_updates.request_id
                  AND r.student_id = current_app_user_id()
                  AND r.status <> 'Resolved'
            )
        )
    );

-- Request Events: students see non-internal events on their own requests; staff see all
DROP POLICY IF EXISTS events_select_policy ON request_events;
CREATE POLICY events_select_policy ON request_events
    FOR SELECT
    USING (
        current_app_user_role() = 'staff'
        OR (
            is_internal = FALSE
            AND EXISTS (
                SELECT 1 FROM maintenance_requests r
                WHERE r.id = request_events.request_id
                  AND r.student_id = current_app_user_id()
            )
        )
    );
