
CREATE TABLE public.drift_reports (
    id bigint NOT NULL,
    model_name character varying(128) NOT NULL,
    version character varying(64) NOT NULL,
    feature_name character varying(128) NOT NULL,
    test_type character varying(32) NOT NULL,
    statistic double precision NOT NULL,
    p_value double precision,
    psi_score double precision,
    drift_detected boolean DEFAULT false NOT NULL,
    threshold double precision NOT NULL,
    sample_size integer,
    reported_at timestamp with time zone DEFAULT now()
);

CREATE SEQUENCE public.drift_reports_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

ALTER SEQUENCE public.drift_reports_id_seq OWNED BY public.drift_reports.id;

CREATE TABLE public.feature_definitions (
    id integer NOT NULL,
    feature_group character varying(128) NOT NULL,
    name character varying(128) NOT NULL,
    dtype character varying(64) NOT NULL,
    description text,
    default_value text,
    tags jsonb DEFAULT '{}'::jsonb,
    created_at timestamp with time zone DEFAULT now()
);

CREATE SEQUENCE public.feature_definitions_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

ALTER SEQUENCE public.feature_definitions_id_seq OWNED BY public.feature_definitions.id;

CREATE TABLE public.feature_groups (
    id integer NOT NULL,
    name character varying(128) NOT NULL,
    description text,
    tags jsonb DEFAULT '{}'::jsonb,
    created_at timestamp with time zone DEFAULT now(),
    updated_at timestamp with time zone DEFAULT now()
);

CREATE SEQUENCE public.feature_groups_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

ALTER SEQUENCE public.feature_groups_id_seq OWNED BY public.feature_groups.id;

CREATE TABLE public.feature_values (
    id bigint NOT NULL,
    feature_group character varying(128) NOT NULL,
    entity_id character varying(256) NOT NULL,
    feature_name character varying(128) NOT NULL,
    feature_value text,
    event_timestamp timestamp with time zone NOT NULL,
    created_at timestamp with time zone DEFAULT now()
);

CREATE SEQUENCE public.feature_values_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

ALTER SEQUENCE public.feature_values_id_seq OWNED BY public.feature_values.id;

CREATE TABLE public.model_deployments (
    id integer NOT NULL,
    model_name character varying(128) NOT NULL,
    version character varying(64) NOT NULL,
    artifact_uri text NOT NULL,
    framework character varying(64),
    is_active boolean,
    config json,
    deployed_at timestamp with time zone,
    updated_at timestamp with time zone
);

CREATE SEQUENCE public.model_deployments_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

ALTER SEQUENCE public.model_deployments_id_seq OWNED BY public.model_deployments.id;

CREATE TABLE public.model_metrics_history (
    id bigint NOT NULL,
    model_name character varying(128) NOT NULL,
    version character varying(64) NOT NULL,
    metric_name character varying(128) NOT NULL,
    metric_value double precision NOT NULL,
    step integer DEFAULT 0,
    "timestamp" timestamp with time zone DEFAULT now()
);

CREATE SEQUENCE public.model_metrics_history_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

ALTER SEQUENCE public.model_metrics_history_id_seq OWNED BY public.model_metrics_history.id;

CREATE TABLE public.model_versions (
    id integer NOT NULL,
    model_name character varying(128) NOT NULL,
    version character varying(64) NOT NULL,
    stage character varying(32) DEFAULT 'staging'::character varying NOT NULL,
    artifact_uri text NOT NULL,
    framework character varying(64),
    python_version character varying(16),
    description text,
    tags jsonb DEFAULT '{}'::jsonb,
    metrics jsonb DEFAULT '{}'::jsonb,
    params jsonb DEFAULT '{}'::jsonb,
    created_at timestamp with time zone DEFAULT now(),
    updated_at timestamp with time zone DEFAULT now()
);

CREATE SEQUENCE public.model_versions_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

ALTER SEQUENCE public.model_versions_id_seq OWNED BY public.model_versions.id;

CREATE TABLE public.prediction_logs (
    id integer NOT NULL,
    model_name character varying(128) NOT NULL,
    version character varying(64) NOT NULL,
    input_hash character varying(64),
    latency_ms integer,
    status character varying(16),
    predicted_at timestamp with time zone
);

CREATE SEQUENCE public.prediction_logs_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

ALTER SEQUENCE public.prediction_logs_id_seq OWNED BY public.prediction_logs.id;

CREATE TABLE public.reference_distributions (
    id integer NOT NULL,
    model_name character varying(128) NOT NULL,
    version character varying(64) NOT NULL,
    feature_name character varying(128) NOT NULL,
    samples json NOT NULL,
    bin_edges json,
    bin_counts json,
    sample_count integer,
    created_at timestamp with time zone,
    updated_at timestamp with time zone
);

CREATE SEQUENCE public.reference_distributions_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

ALTER SEQUENCE public.reference_distributions_id_seq OWNED BY public.reference_distributions.id;

CREATE TABLE public.registered_models (
    id integer NOT NULL,
    name character varying(128) NOT NULL,
    description text,
    tags jsonb DEFAULT '{}'::jsonb,
    created_at timestamp with time zone DEFAULT now(),
    updated_at timestamp with time zone DEFAULT now()
);

CREATE SEQUENCE public.registered_models_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

ALTER SEQUENCE public.registered_models_id_seq OWNED BY public.registered_models.id;

CREATE TABLE public.retraining_jobs (
    id bigint NOT NULL,
    model_name character varying(128) NOT NULL,
    trigger_type character varying(32) NOT NULL,
    status character varying(32) DEFAULT 'pending'::character varying NOT NULL,
    triggered_at timestamp with time zone DEFAULT now(),
    started_at timestamp with time zone,
    completed_at timestamp with time zone,
    error_message text,
    metadata jsonb DEFAULT '{}'::jsonb
);

CREATE SEQUENCE public.retraining_jobs_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

ALTER SEQUENCE public.retraining_jobs_id_seq OWNED BY public.retraining_jobs.id;

CREATE TABLE public.scheduled_triggers (
    id integer NOT NULL,
    model_name character varying(128) NOT NULL,
    cron_expr character varying(64) NOT NULL,
    enabled character varying(8),
    created_at timestamp with time zone,
    updated_at timestamp with time zone
);

CREATE SEQUENCE public.scheduled_triggers_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

ALTER SEQUENCE public.scheduled_triggers_id_seq OWNED BY public.scheduled_triggers.id;

ALTER TABLE ONLY public.drift_reports ALTER COLUMN id SET DEFAULT nextval('public.drift_reports_id_seq'::regclass);

ALTER TABLE ONLY public.feature_definitions ALTER COLUMN id SET DEFAULT nextval('public.feature_definitions_id_seq'::regclass);

ALTER TABLE ONLY public.feature_groups ALTER COLUMN id SET DEFAULT nextval('public.feature_groups_id_seq'::regclass);

ALTER TABLE ONLY public.feature_values ALTER COLUMN id SET DEFAULT nextval('public.feature_values_id_seq'::regclass);

ALTER TABLE ONLY public.model_deployments ALTER COLUMN id SET DEFAULT nextval('public.model_deployments_id_seq'::regclass);

ALTER TABLE ONLY public.model_metrics_history ALTER COLUMN id SET DEFAULT nextval('public.model_metrics_history_id_seq'::regclass);

ALTER TABLE ONLY public.model_versions ALTER COLUMN id SET DEFAULT nextval('public.model_versions_id_seq'::regclass);

ALTER TABLE ONLY public.prediction_logs ALTER COLUMN id SET DEFAULT nextval('public.prediction_logs_id_seq'::regclass);

ALTER TABLE ONLY public.reference_distributions ALTER COLUMN id SET DEFAULT nextval('public.reference_distributions_id_seq'::regclass);

ALTER TABLE ONLY public.registered_models ALTER COLUMN id SET DEFAULT nextval('public.registered_models_id_seq'::regclass);

ALTER TABLE ONLY public.retraining_jobs ALTER COLUMN id SET DEFAULT nextval('public.retraining_jobs_id_seq'::regclass);

ALTER TABLE ONLY public.scheduled_triggers ALTER COLUMN id SET DEFAULT nextval('public.scheduled_triggers_id_seq'::regclass);

ALTER TABLE ONLY public.drift_reports
    ADD CONSTRAINT drift_reports_pkey PRIMARY KEY (id);

ALTER TABLE ONLY public.feature_definitions
    ADD CONSTRAINT feature_definitions_feature_group_name_key UNIQUE (feature_group, name);

ALTER TABLE ONLY public.feature_definitions
    ADD CONSTRAINT feature_definitions_pkey PRIMARY KEY (id);

ALTER TABLE ONLY public.feature_groups
    ADD CONSTRAINT feature_groups_name_key UNIQUE (name);

ALTER TABLE ONLY public.feature_groups
    ADD CONSTRAINT feature_groups_pkey PRIMARY KEY (id);

ALTER TABLE ONLY public.feature_values
    ADD CONSTRAINT feature_values_pkey PRIMARY KEY (id);

ALTER TABLE ONLY public.model_deployments
    ADD CONSTRAINT model_deployments_pkey PRIMARY KEY (id);

ALTER TABLE ONLY public.model_metrics_history
    ADD CONSTRAINT model_metrics_history_pkey PRIMARY KEY (id);

ALTER TABLE ONLY public.model_versions
    ADD CONSTRAINT model_versions_model_name_version_key UNIQUE (model_name, version);

ALTER TABLE ONLY public.model_versions
    ADD CONSTRAINT model_versions_pkey PRIMARY KEY (id);

ALTER TABLE ONLY public.prediction_logs
    ADD CONSTRAINT prediction_logs_pkey PRIMARY KEY (id);

ALTER TABLE ONLY public.reference_distributions
    ADD CONSTRAINT reference_distributions_pkey PRIMARY KEY (id);

ALTER TABLE ONLY public.registered_models
    ADD CONSTRAINT registered_models_name_key UNIQUE (name);

ALTER TABLE ONLY public.registered_models
    ADD CONSTRAINT registered_models_pkey PRIMARY KEY (id);

ALTER TABLE ONLY public.retraining_jobs
    ADD CONSTRAINT retraining_jobs_pkey PRIMARY KEY (id);

ALTER TABLE ONLY public.scheduled_triggers
    ADD CONSTRAINT scheduled_triggers_model_name_key UNIQUE (model_name);

ALTER TABLE ONLY public.scheduled_triggers
    ADD CONSTRAINT scheduled_triggers_pkey PRIMARY KEY (id);

CREATE INDEX idx_drift_model ON public.drift_reports USING btree (model_name, version, reported_at DESC);

CREATE INDEX idx_fv_entity_group ON public.feature_values USING btree (feature_group, entity_id);

CREATE INDEX idx_fv_timestamp ON public.feature_values USING btree (event_timestamp DESC);

CREATE INDEX idx_jobs_model ON public.retraining_jobs USING btree (model_name, triggered_at DESC);

CREATE INDEX idx_metrics_model ON public.model_metrics_history USING btree (model_name, version);

ALTER TABLE ONLY public.feature_definitions
    ADD CONSTRAINT feature_definitions_feature_group_fkey FOREIGN KEY (feature_group) REFERENCES public.feature_groups(name) ON DELETE CASCADE;

ALTER TABLE ONLY public.model_versions
    ADD CONSTRAINT model_versions_model_name_fkey FOREIGN KEY (model_name) REFERENCES public.registered_models(name) ON DELETE CASCADE;

