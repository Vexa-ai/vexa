# tools

What an agent or a person can be offered to do: the tools every brain has, and those that packages bring.

## Why it is here

An agent that is shown everything chooses badly. It should see what fits the record in front of it, and a tool should do exactly what it
says.

## How it works

```
a record is open ──> the tools that fit it ──> one is called ──> its steps, as the caller
```

A package describes a tool as data: its name, what it asks for, and steps from a fixed list. For example, `finish` is offered on an open
task that is not done; its one step sets the state. No code of a package runs here.

## The tree

```
tools/
  README.md           this page
  needs_above.py            What this folder asks of the folders above it
  call.py             One call of a declared tool: its steps run as the caller, and what it leaves open
  call_inputs.py      What a declared tool's inputs become in its steps: placeholders filled, inputs checked
  call_limits.py      What a declared tool's steps may touch: ids, boxes, kinds, what the caller sent
  declared_tools.py   The tools packages declare: found, checked when written, and offered to who may use them
  generic_tools.py    The tools every brain has: read, find, walk and batch
  inbox.py            The inbox on tool replies: the records a Setup declares as due for the caller
  input_keys.py       A record keyed by a tool call's own inputs
  offer.py            Which tools an open record offers, and why one does not fit
  operator_records.py Which records of the operator's a tool without its vouch may touch
  problems.py         What is wrong with a described tool, in plain words, before it is ever offered
  reads.py            A tool's read steps, with the check of their size before they run
  session.py          Which declared tools an agent is offered, given the node it has open in its session
  tool_list.py        The list of tools one caller is shown, kept until a change moves it
  call.py            How often each tool is called
  __init__.py         the folder is a package
```

## What always holds

- A tool gives the caller no right they lack.
- A tool that cannot run is refused when it is written, not when somebody calls it.

## Run and check it alone

From the folder `brain/`:

```
python3 core/tests/api/run.py tools/      # no database
```

## Also in this folder

- `tool_names.py` The name each declared tool is called by, for one caller.
