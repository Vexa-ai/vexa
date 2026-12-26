- **Brain: the connector sign-in answers 400 to a parameter that is not text.** A token request whose JSON body gives
  one of the parameters the token door reads as a number, list, object or boolean, and a client registration whose
  `grant_types` holds anything but text, now get `400 invalid_request` or `400 invalid_client_metadata` instead of a server
  error. A parameter given as null counts as absent.
