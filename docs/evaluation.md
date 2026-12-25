# How accurate is it?

Measured on 25 December 2026. You can recompute every number on this page from the files in
[`evaluation/`](../evaluation), without an AI login:

```bash
uv run python evaluation/evaluate.py score test
uv run python evaluation/evaluate.py score dev
```

## What was measured

80 open internships were drawn at random from the stored postings with technical, product or
trading titles, in two sets of 40. Each set mixes India or remote (14), other countries (13) and the
US (13).

- **Development set.** Its errors were used to fix the prompt and the rules, so its scores are
  flattering.
- **Test set.** One posting per company, and no company from the development set. The labels were
  committed (`ac1c162`) after the code was frozen (`cddf9c0`) and before any reader ran. It was
  scored once.

A label lists every hard requirement a posting states: 134 in the test set, across degree,
graduation date, work authorization, field of study, start date, length, grades, language,
experience, remote location and university.

## Test set results

| Reader | Claims that are correct | Stated requirements found |
|---|---|---|
| Regular expressions (5 of the 11 fields) | 30/44 = 68% (53-80%) | 30/48 = 62% (48-75%) |
| Claude Haiku 5.5 | 113/116 = 97% (93-99%) | 113/123 = 92% (86-96%) |
| Claude Opus 5.6 | 128/128 = 100% (97-100%) | 128/129 = 99% (96-100%) |

Brackets are 95% Wilson intervals. What matters more is the final decision (can apply, ask first
or ruled out), compared here for three invented people with different countries and degrees. "Haiku
then Opus" is what the tool does: Haiku reads everything and Opus reads again whatever Haiku did
not rule out.

| Same decision as the labels | Bachelor's, India | Master's, US citizen | PhD, Germany |
|---|---|---|---|
| Regular expressions | 26/40 | 30/40 | 32/40 |
| Haiku alone | 39/40 | 40/40 | 40/40 |
| Haiku then Opus | 40/40 | 40/40 | 40/40 |

40 out of 40 has a 95% interval of 91-100%, so expect some wrong decisions over hundreds of
postings.

## Reasons to trust this less than it looks

- **The labels were written by Claude Opus 5.6, which is also the second reader.** It wrote them
  from the full text, before any reader ran, but no person has checked them. If the model
  misunderstands a kind of sentence, the label and the reading can be wrong together, and this test
  would not notice. An independent check by a person is the most useful thing to add.
- **Some postings can be read more than one way.** 33 labels in the test set accept a second
  answer, listed under `also_ok` with a note. With only the first answer accepted, Opus gets
  125/128 correct and finds 125/134, Haiku gets 108/116 and 108/134, and the final decision matches
  39/40 for each of the three people.
- **Haiku's answers vary.** Two runs over the development set, with nearly the same prompt, found
  95% and 86% of the requirements. That is why Opus reads the survivors.
- **It is 80 English-language internship postings.** Nothing here says how well it reads full-time
  jobs or other languages.
- **The match score has not been evaluated.** The part that compares a posting with your
  experience drops quotes and facts that do not exist, but nobody has measured whether its ranking
  is any good.

## What the errors were

On the test set Opus missed one requirement: it did not turn "from July to September" into a
length. Haiku made ten mistakes. It missed two degree rules and a grade cut-off, for example, and
read graduating in "Fall/Winter 2027" as starting in December 2026. None of the mistakes turned into "you can apply" for someone who was ruled
out.

## Cost

At list price in December 2026, Haiku cost $0.043 for 40 postings and Opus $1.15, about 27 times as
much. Reading 300 postings and re-reading 40 comes to about $1.50, before matching.
