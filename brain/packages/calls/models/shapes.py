from pkg import Field, Shape


class Participant(Shape):
    """one person in a call as the meetings service names them (meeting.participants): never a guess, never an email"""
    name = Field(max=200, note="the name the call showed or the invitation gave; an invitee may have none")
    email = Field(max=300, note="no longer kept: the meetings connection keeps no email; an invitee's address is only in the group-only CallGuests")
    source = Field(max=40, note="where the service took it from: invite (who was asked) or speaker (who was heard)")
