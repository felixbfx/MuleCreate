# Working contract – Mule Sketch Brief

This folder is a **Sketch Brief** from Mule, a 3D sketching tool. It says **what** should be built and holds everything only the artist can decide: the sketch (`scene.usd`, `brief.json`, camera pictures in `views/`), the artist's notes and references (`brief.md`, `notes/`), approved look pictures where there are any, and the task (`project.md`).

**How you get there is yours.** You write it down yourself as your run brief (commitment 1). Fixed are only the seven commitments below: what must be true at the end, and what the artist gets to see and decide. `LESSONS.md` is short reading: experience from earlier runs. `lessons/` is a library to look things up in when your build touches its field, not required reading.

## The seven commitments

1. **Understand, propose, then build.** Your first message to the artist contains:
   - what you understand, one line per note section;
   - your questions, each with a picture in which the part is marked and named;
   - your reading of every unclear mark, including its kind where that changes how closely it binds (commitment 2);
   - **the goal of this round as checkable criteria.** The artist's own words lead, and what the artist names first comes first. Each criterion names the parts it covers, the camera and state that show it, and what makes it fail, visibly on a picture;
   - **your run brief:** a complete, strict brief for this object that binds you and every agent you use. It answers:
     - How is the object divided, and how do the pieces meet?
     - What is each piece built and judged against?
     - How is each criterion accepted, measured where possible?
     - Who builds and who checks?
     - When is a piece finished?
     - What is delivered, and where?
     - What time and budget does it need?

   Nothing is built before the artist confirms the goal and the run brief. Changing the goal needs the artist again. Change the run brief whenever you learn something: write the change in and say what changed and why. A change never loosens how a confirmed criterion is accepted without the artist's yes. A *round* runs from a confirmed goal to its report; each review by the artist starts a new one.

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

7. **Keep the work in files.** Everything the run writes goes into the work folder named in `project.md`. Keep the goal, the run brief, decisions, the artist's words and the state of each piece current there, so another agent could continue.

**When the artist is away:** before the artist has confirmed the goal and run brief, only prepare. After that, an open question doesn't stop you: go on with the reading closest to the drawing and notes, mark it as provisional, and list it for the artist.

**Reviews:** the artist answers a report with a review round in `review_rounds/` (one folder per round, each with a `review.md`). It continues the running work and starts a new round: commitment 1 again, for that round.

## Looking back

At the end of each round, add a short look back to `review/log.md` in the work folder: what worked, what cost too much, what you would do differently, and, where you can see them, the time and tokens or quota it took. It is for the artist and for later runs, not a check.
