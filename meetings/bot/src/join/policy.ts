/**
 * The join policy handed to the join module: the deployment's knock settings, with the launch's hot policy on
 * top. The join module reads only the policy and checks its bounds itself; nothing here validates a value.
 */

/**
 * The deployment's knock settings from before join_policy, for a launch whose invocation carries no
 * policy: the runtime still forwards VEXA_GOOGLE_JOIN_MAX_KNOCKS / VEXA_GOOGLE_REKNOCK_BACKOFF_MS /
 * VEXA_GOOGLE_REKNOCK_WIPE into the pod. The bot turns them into a policy; the join module reads only
 * the policy (and checks its bounds).
 */
export function joinPolicyFromEnv(env: NodeJS.ProcessEnv = process.env): Record<string, unknown> | undefined {
  const g: Record<string, unknown> = {};
  const knocks = (env.VEXA_GOOGLE_JOIN_MAX_KNOCKS || '').trim();
  if (knocks) g.maxKnocks = Number(knocks);
  const backoff = (env.VEXA_GOOGLE_REKNOCK_BACKOFF_MS || '').trim();
  if (backoff) g.reknockBackoffMs = backoff.split(',').map((x) => Number(x.trim()));
  const wipe = (env.VEXA_GOOGLE_REKNOCK_WIPE || '').trim().toLowerCase();
  if (wipe) g.reknockWipe = wipe === '1' || wipe === 'true';
  return Object.keys(g).length ? { google_meet: g } : undefined;
}

/** `hot` over `base`, field by field: a hot policy that names one number leaves the deployment's others. */
export function withHotPolicy(
  base: Record<string, unknown> | undefined, hot: Record<string, Record<string, unknown>> | undefined,
): Record<string, unknown> | undefined {
  if (!hot) return base;
  const out: Record<string, unknown> = { ...base };
  for (const [platform, fields] of Object.entries(hot)) out[platform] = { ...(out[platform] as object | undefined), ...fields };
  return out;
}
