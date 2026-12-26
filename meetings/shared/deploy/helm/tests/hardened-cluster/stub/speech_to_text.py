"""Stand-in for the speech-to-text service inside the cluster's network (OpenAI audio/transcriptions shape)."""


class SpeechToText:
    def get_stt(self):
        self.send(200, {"status": "ok", "service": "bank-profile stt stub"})

    def post_stt(self):
        self.body()
        self.send(200, {"text": "bank profile stub transcript", "language": "en", "segments": [
            {"id": 0, "start": 0.0, "end": 1.0, "text": "bank profile stub transcript"}]})
