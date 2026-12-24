"""Stand-in answers of outside services: what the broker would have brought back. No key and no network."""


class NotAnswered(Exception):
    """A call the test gives no answer for. Refused, so a package cannot come to rely on a call nobody wrote down."""


class Outside:
    def __init__(self, answers):
        """answers: {call name: answer}, as in a package's tests/alone.json"""
        self.answers, self.asked = answers, []

    def call(self, call, args):
        """The answer written for this call; every call is kept in `asked` for the test to read"""
        self.asked.append((call, args))
        if call not in self.answers:
            raise NotAnswered("no answer is written for the outside call %s" % call)
        return self.answers[call]
