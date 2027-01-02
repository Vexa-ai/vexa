-- One write is done once. Its sender gives it a number; the answer is kept under that number, in the same write, and whoever sends it again gets the same answer.
-- This is work and no history: it goes after the days of a Setting.
SET ROLE core_owner;

-- * The answer to a write the caller did before under this number: {ops, answer}. NULL: there was none.
CREATE FUNCTION core_answer_of(request text) RETURNS jsonb LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE me uuid := public.core_caller();
BEGIN
  RETURN (SELECT jsonb_build_object('ops', d.ops, 'answer', d.answer) FROM public.done d WHERE d.account = me AND d.request = core_answer_of.request);
END$$;

-- * Remembers it, last of all in the write. `ops` is a hash of what was asked. A twin that was faster holds the number: 23505 takes this whole write back, and
-- the twin's answer is the answer. The API has asked core_answer_of first, and refuses a number that was used for other words.
CREATE FUNCTION core_save_answer(request text, ops text, answer jsonb) RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE me uuid := public.core_caller();
BEGIN
  INSERT INTO public.done (account, request, ops, answer) VALUES (me, core_save_answer.request, core_save_answer.ops, core_save_answer.answer);
END$$;

-- * Takes out at most so many that are past their days. A Setting of whole days, so a write that is sent again soon finds its answer.
CREATE FUNCTION core_end_answers(most int) RETURNS int LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE gone int;
BEGIN
  DELETE FROM public.done d WHERE (d.account, d.request) IN (
    SELECT o.account, o.request FROM public.done o WHERE o.at < public.core_kept_since('answers_keep_days') ORDER BY o.at LIMIT most FOR UPDATE SKIP LOCKED);
  GET DIAGNOSTICS gone = ROW_COUNT;
  RETURN gone;
END$$;
