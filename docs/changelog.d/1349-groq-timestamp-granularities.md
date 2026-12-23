- **Transcription backends that check the OpenAI schema, such as Groq, work again (#1349).** Such a
  backend answers `400 unknown param` to the word-timestamp field Vexa sent, so every live segment
  failed and the meeting ended without a transcript. The bot now sends the field as the API's array
  when the backend refuses the plain one, and leaves it out when both are refused. The bundled
  transcription service reads both. See [Bring your own STT](/how-to/custom-stt).
