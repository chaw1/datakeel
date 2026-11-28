// Response types generated from the research audit OpenAPI schemas.
import type { components } from "../../api/generated";

export type MetricVerificationResult = {
  coverage: string[];
  db_version?: string | null;
  evidence_binding: "not_supplied" | "current" | "stale";
  execution_ms: number;
  generation_ms: number;
  instances: number;
  minimization_instances: number;
  reason?: string | null;
  scope: VerificationScope;
  status: Outcome;
  witness?: SqlWitness | null;
  readonly witness_json: string | null;
};

type VerificationScope = {
  definition_digest: Digest;
  dialect: "sqlite" | "postgres";
  max_instances: number;
  max_rows: number;
  metric_version: number;
  profile_digest: Digest;
  reference_digest?: Digest | null;
  reference_version?: number | null;
  request_digest: Digest;
  scope_digest: Digest;
  seed: number;
};

type Outcome =
  "COUNTEREXAMPLE" | "NO_COUNTEREXAMPLE_WITHIN_BUDGET" | "UNRESOLVED";

type SqlWitness = {
  actual: components["schemas"]["QueryResult"];
  db_version: string;
  difference: Difference;
  expected: components["schemas"]["QueryResult"];
  fixture_digest: Digest;
  queries: components["schemas"]["CompiledQuery"][];
  request: MetricVerificationRequest;
  rows: FixtureRows;
  scope: VerificationScope;
};

type Digest = string;

type Difference = "compiler" | "reference_compiler" | "revision";

type MetricVerificationRequest = {
  dimensions: DimensionDefinition[];
  limits?: QueryLimits;
  max_instances: number;
  max_rows: number;
  metric: components["schemas"]["MetricCard"];
  ordered: boolean;
  prior_scope_digest?: Digest | null;
  profile: FixtureProfile;
  query: CompileRequest;
  reference_metric?: components["schemas"]["MetricCard"] | null;
  required_semantics: string[];
  seed: number;
};

type FixtureRows = components["schemas"]["Scalar"][][];

type DimensionDefinition = {
  column: string;
  english_name?: string | null;
  id: string;
  name: string;
  synonyms?: string[];
  value_synonyms?: {
    [key: string]: string[];
  };
  values?: string[];
};

type QueryLimits = {
  max_rows: number;
  timeout_ms: number;
};

type FixtureProfile = {
  columns: FixtureColumn[];
  primary_key: string[];
  unique_keys: string[][];
  unsupported_constraints: string[];
};

type CompileRequest = {
  dialect: "sqlite" | "postgres";
  filters?: components["schemas"]["MetricFilter"][];
  group_by?: string[];
  slices?: components["schemas"]["DimensionSlice"][];
  time_grain?: ("day" | "month" | "quarter" | "year") | null;
  time_range?: components["schemas"]["TimeRange"] | null;
};

type FixtureColumn = {
  kind: "integer" | "real" | "boolean" | "text" | "date" | "timestamp";
  maximum?: number | null;
  minimum?: number | null;
  name: string;
  nullable: boolean;
  unique: boolean;
};
