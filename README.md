# eligible-roles

**Finds live internships on company job boards and tells you which ones you can really apply to, with
the sentence from the posting that proves it.**

Most job tools rank postings by how well they match your resume. Many of those postings were never
open to you: they want a PhD student, someone graduating in 2027, or someone who needs no visa. That
rule is often one sentence near the end. This tool finds the rule first and ranks what is left.

For an invented mechanical engineering student in India who graduates in May 2028, a trading
internship in Hong Kong comes out like this:

```
ask    work authorization   You need a visa for HK and the posting does not mention sponsorship
pass   graduation           Wants graduation 2027-08 to 2028-12
pass   field of study       Wants Finance, Science, Technology, Engineering, Mathematics, ...
pass   duration             At least 6 weeks
pass   start date           Starts 2027-06 to 2027-12
```

## How it works

1. **Collect.** It reads public job-board APIs (Greenhouse, Lever, Ashby, Workable, Himalayas) for
   about 2,200 companies. On 25 December 2026 that gave 3,681 open internships.
2. **Read.** Claude Haiku 5.5 turns each posting into typed claims such as degree, graduation range
   and visa policy. Every claim must come with a quote.
3. **Check.** Code looks for the quote in the posting and checks that the numbers and names in the
   claim are in it. A claim that fails becomes a question for you. It is never used to rule a job
   out.
4. **Decide.** Plain code compares the claims with your profile: can apply, ask first, or ruled out.
   No model takes part. If a visa is needed and the posting is silent, the answer is "ask first".
5. **Read again.** Claude Opus 5.6 re-reads what survived, because a missed rule there would cost
   you an application.
6. **Rank and prepare.** It pairs what the job wants with facts you wrote about yourself, and drafts
   a packet for one role: what you have, what you lack, and a short note to rewrite.

It never submits, emails or posts anything.

## How accurate is it?

Tested on 40 postings that were labelled before any reader saw them:

| | Claims that are correct | Stated requirements found |
|---|---|---|
| Regular expressions | 68% | 62% |
| Claude Haiku 5.5 | 97% | 92% |
| Claude Opus 5.6 | 100% (128/128) | 99% (128/129) |

The full pipeline reached the same decision as the labels on 40 of 40 postings (95% interval
91-100%) for each of three invented applicants.

Read that with care. The labels were written by Claude Opus 5.6, the same model as the second reader,
and no person has checked them, so a mistake they share would not show. The
[evaluation notes](docs/evaluation.md) have the method, the intervals, the errors and the stricter
score.

## Run it

You need [uv](https://docs.astral.sh/uv/) and one Claude login: Claude Code, or the API.

```bash
git clone https://github.com/DhanushAleti/eligible-roles && cd eligible-roles
uv sync
mkdir -p private && cp examples/profile.yaml private/   # then edit it: this is you

uv run eligible fetch                 # read the boards; the first run is slow, to be polite
uv run eligible shortlist             # writes private/shortlist.html
uv run eligible packet <id>           # one application, for you to finish and send
uv run eligible track <id> applied    # then: uv run eligible status
```

`shortlist --no-ai` uses regular expressions and needs no login, but it misses a lot. Runs stop at
`--budget` dollars at list price, and every answer is saved, so nothing is paid for twice.

To use the API instead of Claude Code:

```bash
uv sync --extra api
ant auth login   # or set ANTHROPIC_API_KEY, ant CLI: https://platform.claude.com/docs/en/cli-sdks-libraries/cli/quickstart
uv run eligible shortlist --backend api
```

Your profile, the database and your packets live in `private/`, which git ignores. Your facts are
sent to Claude when it compares or drafts, and nowhere else.

## Limits

- It cannot get you a job. It saves you from applications that could not have worked.
- It covers companies on those five sources. Workday, LinkedIn, Indeed and SmartRecruiters are left
  out because they have no public API for this or their robots.txt says no.
- The API backend has not been run live. Everything measured here went through Claude Code.
- The AI shortlist has not finished a full run yet. Its reading, checking and rules are measured
  above and a packet was made for a real role, but the whole command has only run to the end with
  scripted answers or with `--no-ai`.
- `eligible publish`, which writes a public list of roles, is tested only with scripted answers.
- Nobody has measured whether the ranking by fit is any good.
- Postings change. Read the posting yourself before you rely on an answer.

## Credits

Company boards were found through links in the
[SimplifyJobs](https://github.com/SimplifyJobs/Summer2027-Internships) and
[vanshb03](https://github.com/vanshb03/Summer2027-Internships) internship lists. Two smaller projects
work on nearby problems: [juanlentino/can-i-apply](https://github.com/juanlentino/can-i-apply) labels
visa policy with rules, and [sherrykisilu/can-i-apply](https://github.com/sherrykisilu/can-i-apply)
checks which countries a remote job accepts.

Posting texts belong to the companies, so this repository keeps links, hashes and labels, not texts.

MIT licence.
