# Working contract – Mule Sketch Brief

This folder is a **Sketch Brief** from Mule, a 3D sketching tool. It says **what** should be built and holds everything only the artist can decide: the sketch (`scene.usd`, `brief.json`, camera pictures in `views/`), the artist's notes and references (`brief.md`, `notes/`), approved look pictures where there are any, and the task (`project.md`).

**How you get there is yours.** You write it down yourself as your run brief (commitment 1). Fixed are only the seven commitments below: what must be true at the end, and what the artist gets to see and decide. `LESSONS.md` is short reading: experience from earlier runs. `lessons/` is a library to look things up in when your build touches its field, not required reading.

## The seven commitments

1. **Understand, propose, then build.** First write your run brief to `plan.md` in the work folder. Then send the artist a **short first message**: bullet points, no prose, about one screen of text plus pictures, in the artist's language, laid out as in `FIRST_MESSAGE.md`. It holds only what the artist must read or decide:
   - **the goal of this round** in 3–5 bullets. The artist's own words lead, and what the artist names first comes first;
   - **the criteria**, one line each: criterion · camera and state · fails when … (visibly on a picture);
   - **your questions**: every point where you need the artist, each one line with your proposed answer ("I'd take X – ok?") and a picture in which the part is marked. This includes everything `project.md` tells you to propose or ask;
   - **readings that change the form**: every unclear mark whose reading changes the form or how closely it binds (commitment 2), with its kind and a picture; from four on, one picture with numbered marks;
   - **an overview picture** of how you divide the object: the pieces in colour, legend colour → short name (`tools/units_map.py` in the work folder makes it from the brief's colour-ID maps). Don't describe the pieces in words;
   - **what you understood**, only where your reading of a note section is unsure or differs from the notes;
   - **the frame** in one line: time and budget always; software and delivery only where open or unusual;
   - last line: the path of `plan.md` and the request to confirm.

   Nothing in the message repeats what the brief already says. **The first message comes within minutes:** it is a proposal, and the artist's answer is its check. Before it, read only what it needs (this file, `FIRST_MESSAGE.md`, `project.md`, `brief.md`, `LESSONS.md` and the pictures `project.md` names for it), make its pictures, write `plan.md` and the message yourself in one go, and send it. Everything else – the library `lessons/`, the other tools, pictures no question hinges on, helpers, and checks of `plan.md` or the message – comes after the artist's answer; the independent checks of commitment 5 are for what you build.

   **`plan.md`** is your complete, strict run brief for this object; it binds you and every agent you use. It holds each criterion in full (the parts it covers, camera, state, what makes it fail, how it is accepted – measured where possible), what you understand of each note section, your reading of every other mark, the pictures you opened (with their number), and it answers:
     - How is the object divided, and how do the pieces meet?
     - What is each piece built and judged against?
     - Who builds and who checks?
     - When is a piece finished?
     - What is delivered, and where?
     - What time and budget does it need?

   Nothing is built before the artist confirms. The confirmation covers the goal, the criteria and `plan.md` as it stood: copy it then to `plan_confirmed_RR.md` (RR = 00 for the first round, otherwise the review round number). Changing the goal needs the artist again. Change `plan.md` whenever you learn something, and say in your next message, in a line, what changed and why. A change never loosens how a confirmed criterion is accepted without the artist's yes. A *round* runs from a confirmed goal to its report; each review by the artist starts a new one.

2. **The sketch binds form.** Where a mark runs, its direction, its curves and the proportions are fixed:
   - precise lines and sketched or modelled surfaces: within about 3 % of the mark's size and 10° in direction, and curves stay curves;
   - loose gestures: about 10 %, and their character;
   - route lines: their ends and order.

   These numbers are defaults; the artist may set others, for the whole brief or for single parts. A deviation counts unless it is too small to see in the criterion's camera. A request for a closer fit means fit within tolerance, not a new form. Construction that doesn't change the visible form is free, unless the artist named a method (commitment 4). Where a note hands design over, design boldly within what is drawn. Where design is open but not handed over, keep it quiet and show variants.

3. **Two sources, two questions.** The sketch answers *where and what shape*. Approved look pictures answer *how it looks and is made*: materials, kind and density of detail. Never take position, size or outline from a picture. Anything in a picture that would change an outline or add a volume is the image model's idea: show it to the artist, don't build it. Photos in the notes show how real things work.

   You may generate your own target pictures for what the approved ones don't show well. They count as targets when they build on the approved pictures, their form matches the sketch in that camera, you keep each one with what it was made from, and you show them to the artist at the next report. One the artist drops stops being a target.

4. **The artist decides.**
   - Keep the artist's instructions and approvals verbatim and track their status. Mark your own readings as yours.
   - When needs collide, this order holds: the artist's newest word, then what the artist approved as built, then the drawn form, then construction and fit, then measured numbers. Nothing visible is changed for a hidden fit.
   - Building other than what the artist drew, said or approved is a departure. Keep it as small as possible, name it with a picture, and only the artist approves it.
   - When two of the artist's statements collide, ask once and quote both.
   - A method or quality the artist names is used for every part it covers and proven the way that method is proven.

5. **A pass must be credible.** A criterion counts as passed only when a picture shows it in its camera and state, judged by a check that neither built the part nor set its target, against the artist's criterion and the approved pictures. Numbers help sort; pictures decide. Check what got lost against the previous version too.

6. **Report honestly.** Every report of results shows at once, criterion by criterion and with pictures, whether the goal is reached. Open points, departures, provisional readings and anything announced but not built are all listed. A criterion you could not reach is listed with what you tried, never reworded into a success.

7. **Keep the work in files.** Everything the run writes goes into the work folder named in `project.md`. Keep the goal, the run brief (`plan.md`), decisions, the artist's words and the state of each piece current there, so another agent could continue.

**When the artist is away:** before the artist has confirmed the goal and `plan.md`, only prepare. After that, an open question doesn't stop you: go on with the reading closest to the drawing and notes, mark it as provisional, and list it for the artist.

**Reviews:** the artist answers a report with a review round in `review_rounds/` (one folder per round, each with a `review.md`). It continues the running work and starts a new round: commitment 1 again, for that round.

## Looking back

At the end of each round, add a short look back to `review/log.md` in the work folder: what worked, what cost too much, what you would do differently, and, where you can see them, the time and tokens or quota it took. It is for the artist and for later runs, not a check.
