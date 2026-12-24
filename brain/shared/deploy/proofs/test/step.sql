-- shared/deploy/proofs/test/step.sql · PROOF ONLY (shared/deploy/proofs/ops.sh live upgrade), never a real step: an additive change on a hot table.
-- compat_min: 1
ALTER TABLE public.fact ADD COLUMN IF NOT EXISTS step2_probe text;
