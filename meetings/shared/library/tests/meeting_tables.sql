CREATE TABLE legal_holds (
	id SERIAL NOT NULL,
	scope VARCHAR(16) NOT NULL,
	target TEXT NOT NULL,
	reason TEXT NOT NULL,
	placed_by INTEGER NOT NULL,
	placed_as VARCHAR(16) NOT NULL,
	placed_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
	lifted_by INTEGER,
	lifted_at TIMESTAMP WITH TIME ZONE,
	PRIMARY KEY (id)
);
CREATE INDEX ix_legal_holds_in_force ON legal_holds (scope, target) WHERE lifted_at IS NULL;
CREATE TABLE meetings (
	id SERIAL NOT NULL,
	user_id INTEGER NOT NULL,
	platform VARCHAR(100) NOT NULL,
	platform_specific_id VARCHAR(255),
	status VARCHAR(50) NOT NULL,
	bot_container_id VARCHAR(255),
	start_time TIMESTAMP WITHOUT TIME ZONE,
	end_time TIMESTAMP WITHOUT TIME ZONE,
	data JSONB DEFAULT '{}'::jsonb NOT NULL,
	created_at TIMESTAMP WITHOUT TIME ZONE DEFAULT now(),
	updated_at TIMESTAMP WITHOUT TIME ZONE DEFAULT now(),
	PRIMARY KEY (id)
);
CREATE INDEX ix_meeting_data_gin ON meetings USING gin (data);
CREATE INDEX ix_meeting_transcript_viewers_gin ON meetings USING gin ((data -> 'transcript_viewers') jsonb_path_ops);
CREATE INDEX ix_meeting_user_created_at ON meetings (user_id, created_at);
CREATE INDEX ix_meeting_user_event_order ON meetings (user_id, (status IN ('active', 'awaiting_admission', 'joining', 'requested', 'scheduled', 'stopping')), meeting_event_time(data, start_time, created_at), id);
CREATE INDEX ix_meeting_user_platform_native_id_created_at ON meetings (user_id, platform, platform_specific_id, created_at);
CREATE INDEX ix_meeting_workspace_created_at ON meetings ((data ->> 'workspace_id'), created_at);
CREATE INDEX ix_meeting_workspace_event_order ON meetings ((data ->> 'workspace_id'), (status IN ('active', 'awaiting_admission', 'joining', 'requested', 'scheduled', 'stopping')), meeting_event_time(data, start_time, created_at), id);
CREATE INDEX ix_meetings_created_at ON meetings (created_at);
CREATE INDEX ix_meetings_id ON meetings (id);
CREATE INDEX ix_meetings_platform_specific_id ON meetings (platform_specific_id);
CREATE INDEX ix_meetings_status ON meetings (status);
CREATE INDEX ix_meetings_user_id ON meetings (user_id);
CREATE UNIQUE INDEX uq_meeting_active_user_platform_native ON meetings (user_id, platform, platform_specific_id) WHERE status NOT IN ('completed', 'failed');
CREATE TABLE retention_policies (
	scope VARCHAR(16) NOT NULL,
	target TEXT NOT NULL,
	days INTEGER NOT NULL,
	set_by INTEGER NOT NULL,
	updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
	PRIMARY KEY (scope, target)
);
CREATE TABLE meeting_sessions (
	id SERIAL NOT NULL,
	meeting_id INTEGER NOT NULL,
	session_uid VARCHAR NOT NULL,
	session_start_time TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
	PRIMARY KEY (id),
	CONSTRAINT _meeting_session_uc UNIQUE (meeting_id, session_uid),
	FOREIGN KEY(meeting_id) REFERENCES meetings (id)
);
CREATE INDEX ix_meeting_sessions_id ON meeting_sessions (id);
CREATE INDEX ix_meeting_sessions_meeting_id ON meeting_sessions (meeting_id);
CREATE INDEX ix_meeting_sessions_session_uid ON meeting_sessions (session_uid);
CREATE TABLE transcriptions (
	id SERIAL NOT NULL,
	meeting_id INTEGER NOT NULL,
	start_time FLOAT NOT NULL,
	end_time FLOAT NOT NULL,
	text TEXT NOT NULL,
	speaker VARCHAR(255),
	language VARCHAR(10),
	created_at TIMESTAMP WITHOUT TIME ZONE,
	session_uid VARCHAR,
	segment_id VARCHAR,
	source VARCHAR(32),
	PRIMARY KEY (id),
	FOREIGN KEY(meeting_id) REFERENCES meetings (id)
);
CREATE INDEX ix_transcription_meeting_start ON transcriptions (meeting_id, start_time);
CREATE INDEX ix_transcriptions_id ON transcriptions (id);
CREATE INDEX ix_transcriptions_meeting_id ON transcriptions (meeting_id);
CREATE INDEX ix_transcriptions_session_uid ON transcriptions (session_uid);
CREATE UNIQUE INDEX ix_transcription_meeting_segment ON transcriptions (meeting_id, segment_id) WHERE segment_id IS NOT NULL;
