"""Cards · tasks and questions, whose Types name their own icons."""
from pkg import Field, Package, View, it, ui
from base import Named


class Task(Named):
    """Something to do."""
    due = Field(max=10)

    class Meta:
        icon = "task"


class Question(Named):
    """Something to answer."""
    answer = Field(max=2000)

    class Meta:
        icon = "question"


class TaskView(View):
    on = Task
    page = ui.frame(title=it.name, kids=[ui.kv(rows=[{"label": "Due", "value": it.due}])])


class QuestionView(View):
    on = Question
    page = ui.frame(title=it.name, kids=[ui.kv(rows=[{"label": "Answer", "value": it.answer}])])


package = Package("Cards", "1.0.0", uses={"Base": "^1.1", "Shell": "^2.1"}, audience="everyone")
