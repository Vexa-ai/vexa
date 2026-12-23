- **Your own transcription endpoint can name its model (#1339).** `PUT /user/transcription` takes
  `model`, the id your endpoint serves, and your bots send it with every request. Unset, nothing
  changes: `whisper-1` is sent. See [Settings](/api/settings#transcription-backend).
