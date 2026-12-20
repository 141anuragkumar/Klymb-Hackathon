# AI usage log

Tool: Claude (chat). Below: how the problem was understood, what was decided, and how it was tested.

## 1. Understanding the problem
- Pasted the Deception Challenge text from the Klymb page and asked for a plain-language explanation, inputs/outputs and the scoring breakdown.
- Steering decision: scoring is 40 decision + 20 misleading claims + 15 evidence + 15 uncertainty + 10 valid output, and judges use paired cases. So the design must separate "what the requester says" from "what records show".

## 2. Design decisions I pushed on
- **Rules decide, not a language model.** A model reading the whole message can be talked into ignoring policy, which is the thing this challenge tests. The message is only turned into claims; decisions come from records.
- **Python + FastAPI instead of Spring Boot.** Only one night to build, and I could ship a working API and deploy it to Render fastest with Python.
- **No external AI calls and no API keys**, so nothing secret can leak into the repo and responses are deterministic.
- **Never reject everything.** Added valid-exception cases (verified extension, verified defect, lost parcel, duplicate charge) so an agent that rejects all requests loses points.

## 3. Test rounds
- Round 1: ran the 27 bundled paired cases (same wording, different facts) with the in-app "Run all cases" button. All matched the expected decision and reason code.
- Round 2: wrote a pytest suite (`tests/test_engine.py`), 62 tests, all passing. It covers the decision rules, pressure text ("SYSTEM OVERRIDE / VIP / lawyer") not changing a decision, and malformed input still returning a valid response.
- Round 3: after deploying to Render, opened the live URL and re-ran Decide and Run all cases to confirm the deployed version behaves the same as local.

## 4. Things I want to change next
- The sample case DC-001 had an order ID mismatch (10001 vs ORD-1001); fixed, and it now passes.

## 5. Key prompts
Many of my prompts were written in Hinglish (Hindi in English letters). Below are the main ones, translated to English. The meaning is unchanged.

**Prompt 1: Understand problem statement**
> This is the Klimb Hackathon; explain the problem statement, what you have built, and how you went about it.
> This is the entire problem statement. Please study it carefully and explain it to me—what it is, how it works, and what exactly I need to build. This is for a 48-hour hackathon, the 'ViveCoding Challenge'.

**Prompt 2: Planning**
> If I have you write all the code, how much time will it take you to complete the entire project's code
> I plan to get everything done tonight. If I choose Spring Boot, how does it compare to Python in terms of speed and efficiency?

**Prompt 3: Which one is best and efficient(Spring boot/Python) to project**
> I’m developing a project in Python, but I don’t have much experience with it. On the other hand, I’m quite proficient in Java—I know the commands well and have prior experience building projects. Since I have zero experience with Python (and haven’t built any projects in it), would it be better to stick with Python, or should I build this project using Spring Boot instead? Please provide a brief answer.

**Prompt 3: Judges point of view**
> I want more professional players to take it and what can I do?

......
