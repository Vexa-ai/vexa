# test_doors

Doors for tests: test accounts and an end-to-end person. The end-to-end person is off unless BRAIN_TEST_E2E_PERSON names its owner.
The test-account doors (/api/auth/test/*, the /v1 test doors, the test_new, test_accounts and test_enter tools) answer on every brain
where sign-in is on, to any signed-in person, for test people of their own; no test-lane flag closes them yet.

- `accounts_for_tests.py` A test person's account: the link that opens it once, and the check of who owns it.
- `end_to_end_person.py` The person that end-to-end tests sign in as.
