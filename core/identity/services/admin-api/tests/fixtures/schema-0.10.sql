-- The tables release 0.10.7 creates in an empty database.
CREATE TABLE users (
  id SERIAL NOT NULL,
  email VARCHAR(255) NOT NULL,
  name VARCHAR(100),
  image_url TEXT,
  created_at TIMESTAMP WITHOUT TIME ZONE DEFAULT now(),
  max_concurrent_bots INTEGER DEFAULT '1' NOT NULL,
  data JSONB DEFAULT '{}'::jsonb NOT NULL,
  PRIMARY KEY (id)
);
CREATE UNIQUE INDEX ix_users_email ON users (email);
CREATE INDEX ix_users_id ON users (id);

CREATE TABLE api_tokens (
  id SERIAL NOT NULL,
  token VARCHAR(255) NOT NULL,
  user_id INTEGER NOT NULL,
  scopes TEXT[] DEFAULT '{}'::text[] NOT NULL,
  name VARCHAR(255),
  created_at TIMESTAMP WITHOUT TIME ZONE DEFAULT now(),
  last_used_at TIMESTAMP WITHOUT TIME ZONE,
  expires_at TIMESTAMP WITHOUT TIME ZONE,
  PRIMARY KEY (id),
  FOREIGN KEY(user_id) REFERENCES users (id)
);
CREATE INDEX ix_api_tokens_id ON api_tokens (id);
CREATE UNIQUE INDEX ix_api_tokens_token ON api_tokens (token);
CREATE INDEX ix_api_tokens_user_id ON api_tokens (user_id);

CREATE TABLE meetings (
  id SERIAL NOT NULL,
  user_id INTEGER NOT NULL,
  platform VARCHAR(100) NOT NULL,
  platform_specific_id VARCHAR(255),
  status VARCHAR(50) NOT NULL,
  bot_container_id VARCHAR(255),
  start_time TIMESTAMP WITHOUT TIME ZONE,
  end_time TIMESTAMP WITHOUT TIME ZONE,
  data JSONB NOT NULL,
  created_at TIMESTAMP WITHOUT TIME ZONE DEFAULT now(),
  updated_at TIMESTAMP WITHOUT TIME ZONE DEFAULT now(),
  PRIMARY KEY (id)
);
CREATE INDEX ix_meeting_data_gin ON meetings USING gin (data);
CREATE INDEX ix_meeting_user_platform_native_id_created_at ON meetings (user_id, platform, platform_specific_id, created_at);
CREATE INDEX ix_meetings_created_at ON meetings (created_at);
CREATE INDEX ix_meetings_id ON meetings (id);
CREATE INDEX ix_meetings_platform_specific_id ON meetings (platform_specific_id);
CREATE INDEX ix_meetings_status ON meetings (status);
CREATE INDEX ix_meetings_user_id ON meetings (user_id);

CREATE TABLE calendar_events (
  id SERIAL NOT NULL,
  user_id INTEGER NOT NULL,
  external_event_id TEXT NOT NULL,
  title TEXT,
  start_time TIMESTAMP WITH TIME ZONE NOT NULL,
  end_time TIMESTAMP WITH TIME ZONE,
  meeting_url TEXT,
  platform TEXT,
  status TEXT DEFAULT 'pending' NOT NULL,
  meeting_id INTEGER,
  sync_token TEXT,
  created_at TIMESTAMP WITHOUT TIME ZONE DEFAULT now(),
  PRIMARY KEY (id),
  CONSTRAINT uq_calendar_event_user_ext_id UNIQUE (user_id, external_event_id),
  FOREIGN KEY(meeting_id) REFERENCES meetings (id)
);
CREATE INDEX ix_calendar_events_id ON calendar_events (id);
CREATE INDEX ix_calendar_events_start_time ON calendar_events (start_time);
CREATE INDEX ix_calendar_events_status ON calendar_events (status);
CREATE INDEX ix_calendar_events_user_id ON calendar_events (user_id);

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

CREATE TABLE recordings (
  id SERIAL NOT NULL,
  meeting_id INTEGER,
  user_id INTEGER NOT NULL,
  session_uid VARCHAR,
  source VARCHAR(50) NOT NULL,
  status VARCHAR(50) NOT NULL,
  error_message TEXT,
  created_at TIMESTAMP WITHOUT TIME ZONE DEFAULT now(),
  completed_at TIMESTAMP WITHOUT TIME ZONE,
  PRIMARY KEY (id),
  FOREIGN KEY(meeting_id) REFERENCES meetings (id)
);
CREATE INDEX ix_recording_meeting_session ON recordings (meeting_id, session_uid);
CREATE INDEX ix_recording_user_created ON recordings (user_id, created_at);
CREATE INDEX ix_recordings_created_at ON recordings (created_at);
CREATE INDEX ix_recordings_id ON recordings (id);
CREATE INDEX ix_recordings_meeting_id ON recordings (meeting_id);
CREATE INDEX ix_recordings_session_uid ON recordings (session_uid);
CREATE INDEX ix_recordings_status ON recordings (status);
CREATE INDEX ix_recordings_user_id ON recordings (user_id);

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
  PRIMARY KEY (id),
  FOREIGN KEY(meeting_id) REFERENCES meetings (id)
);
CREATE UNIQUE INDEX ix_transcription_meeting_segment ON transcriptions (meeting_id, segment_id) WHERE segment_id IS NOT NULL;
CREATE INDEX ix_transcription_meeting_start ON transcriptions (meeting_id, start_time);
CREATE INDEX ix_transcriptions_id ON transcriptions (id);
CREATE INDEX ix_transcriptions_meeting_id ON transcriptions (meeting_id);
CREATE INDEX ix_transcriptions_session_uid ON transcriptions (session_uid);

CREATE TABLE media_files (
  id SERIAL NOT NULL,
  recording_id INTEGER NOT NULL,
  type VARCHAR(50) NOT NULL,
  format VARCHAR(20) NOT NULL,
  storage_path VARCHAR(1024) NOT NULL,
  storage_backend VARCHAR(50) NOT NULL,
  file_size_bytes INTEGER,
  duration_seconds FLOAT,
  metadata JSONB DEFAULT '{}'::jsonb NOT NULL,
  created_at TIMESTAMP WITHOUT TIME ZONE DEFAULT now(),
  PRIMARY KEY (id),
  FOREIGN KEY(recording_id) REFERENCES recordings (id)
);
CREATE INDEX ix_media_files_id ON media_files (id);
CREATE INDEX ix_media_files_recording_id ON media_files (recording_id);
