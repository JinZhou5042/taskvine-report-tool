# How to add a chart and a page

This is for whoever writes the next pages. The numbers come from `docs/contract.md`, which lists every table and every
metric. This page says how they get into the browser.

## The way of a number

A number is made once, in `taskvine_report/metrics`. The server sends it as it is, and the page only writes it down.

1. `metrics.compute(facts, name, window, where, **params)` makes the tables of a metric.
2. `GET /api/v2/runs/<run>/metrics/<name>` sends the same as JSON. The other addresses stand at the top of `taskvine_report/server/app.py`.
3. A chart describes with plain values which metrics it needs and which lines it draws.
4. `web/core/format.js` writes the number. It says the same as `formatting.py`, and `tests/test_web.py` compares the two.

So these rules hold.

* A page never adds, divides or rounds numbers to make a new one. When a number is missing, add a table or a column to the metric, write its meaning beside it, and run `python scripts/write_contract.py`. The sum of the shown lines, as in a pile, the share that `percent` writes, and the length between two times of one attempt that both stand on the page are fine.
* Everything comes from the debug log. No page reads another file.
* Attempts of recovery tasks are never added to those of the workflow without a word. The main number is the one of the workflow, as in the terminal, and recovery has its own line. `attempts-ended` in `charts.json` asks for the two.
* The buckets come from the length of the window. The width of the browser never changes a number.
* A value that the log does not say is null and is written as unknown. It is never 0.
* Text from a log goes through `h` and `s` of `web/core/dom.js`, which only make text. A test looks for `innerHTML` and the like.
* Colours stand only in `style.json`. A chart asks for a meaning.

## A chart over time

Its words, its questions and its lines stand in `taskvine_report/charts.json`, which the page and the figure for papers
both read, so each of them is written once.

```json
"attempts-over-time": {
  "title": "Attempts over Time",
  "question": "How many attempts were at the workers?",
  "ask": {"load": {"metric": "load"}},
  "rows": {
    "running": {
      "label": "Attempts at the workers",
      "nothing": "no attempt was running",
      "lines": [
        {"ask": "load", "mark": "stack", "series": ["runs and succeeds", "runs and fails"], "number": "mean"},
        {"ask": "load", "mark": "line", "series": ["connected cores"], "dash": true, "number": "mean"}
      ]
    }
  }
}
```

The key is the id, which is part of the address, so it stays the same. `ask` has the metrics, each with a short name, its
`params` and its `where`. A row says with `per_bucket` that it counts events in each bucket, and with `unit` that its values
are `bytes`, `bytes/s`, a `share` or `seconds`. `number` is what stands in the legend, `total`, `mean`, `high` or `share`,
and `before` are words in front of it. `others` in the place of `series` means all series of the answer but these.

The page adds what only it has, which is the sentence, the heights and what an answer decides. `views/overview.js` and
`views/tasks.js` are the two examples.

```js
export const load = {
  ...chart("attempts-over-time", {ended: {metric: "attempts_ended"}}),      // what only the page asks for
  tell: ({ended}) => "one sentence with the main numbers",                  // can be left out
  rows: [row("attempts-over-time", "running", 240)],                        // or a function of the answers that gives this list
};
```

`row` takes `number` for a number that no word of `charts.json` gives, and `lines` for lines that the answers decide.

`series` is a word in the column `series` of the table `main`. A line has these marks.

| mark | for | extras |
|---|---|---|
| `stack` | parts of a whole that change over time, on top of each other | |
| `bars` | events in each bucket | `below` lets them grow down, which is for failures and losses, and a word that is `hatched` in `style.json` has stripes |
| `line` | one level | `dash` for a limit, `band` also for the lowest and the highest value in each step |
| `range` | the lowest and the highest value of the sum of a stack in each step | |
| `words` | the same two values without drawing them | |

An area shows the mean of each step, and a mean hides what happens within it. So a stack of levels also says the lowest and
the highest value. In transfers under way a line with the mark `range` draws them as a veil above the mean, one shape over the
whole time, and a `line` with `band` has the veil on both sides. Where a stack has the parts of a total, such as the cores, a
veil would change colours that have a meaning. There the mark `words` draws nothing, and the two values stand in the legend
without a sign, in the tooltip.

When one single step of bars is at least 2.5 times as high as the second highest, the axis ends a little above the second
one. The bar is then cut, with a gap across it and its number beside it. A step that is shorter than the others, which is
mostly the last one, is paler, and the tooltip says how long it is. `marks/timeplot.js` does both.

`optional` leaves a line out when it is 0 everywhere, for things that most runs do not have. Like `dash` and `below` it
is true for all series of an entry, or a list of some of them. `fallback` is the
colour of a word that `style.json` does not know. `word` is the entry in `style.json` when it is not the series itself, for
two lines that have the same series from two answers.

An entry of `ask` can have `what`, which says in words what its numbers are, for the note about a filter that it cannot
follow. `lines` in it makes lines from an answer that has another form than the usual one. A row can have `marks`, which are
moments with a text. `part` of the chart is a function of the run that draws something by itself below the rows, on the same
axis and with the same pointer. The timeline is the only one so far.

The card does the rest. It loads and cancels, draws at once with the old numbers when the window changes and again with
the new ones, and has the legend, the pointer, the keys, the explanation, the things left out, and the failed
checks. A filter that a metric does not have is named below the chart.

## A chart without a time axis

Write an object and give it to `dataCard`. `views/tasks.js` has eight of them.

```js
export const waits = {
  ...chart("waits"),                                               // from charts.json, since a paper has it too
  about: ["one more sentence for the explanation"],                // for what no line of the log says
  tell: ({waits}) => "one sentence",
  draw: ({waits}, {run, width}) => "an element or a list of them",
};
```

This is a whole card with nothing but a table, which no paper has, so its words stand in the card. It is for the metric that `docs/develop.md` makes. It goes into `views/workers.js`.

```js
export const temperatures = {
  id: "temperatures", title: "Hottest machines", question: "How hot did the machines get?",
  ask: {hot: {metric: "temperatures"}},
  tell: ({hot}) => hot.counted ? `${some(hot.counted, "connection")} said a temperature.` : `No worker said a temperature ${here()}.`,
  draw: ({hot}) => {
    const rows = rowsOf(hot.tables.main);
    return rows.length ? grid({rows, columns: [
      {name: "Machine", left: true, cell: r => machineLink(r.host, r.host)},
      {name: "Connections", cell: r => count(r.sessions)},
      {name: "Hottest", cell: r => `${level(r.hottest)} °C`}]}) : [];
  },
};
```

Three more places belong to it.

1. Add `data(temperatures)` to the list `all` in the function `workers` at the end of the file, which makes the page.
2. Add its id to `NO_FIGURE` in `tests/test_figures.py`, since a paper has no figure of it.
3. Add `first=AS_IT_IS` to the decorator of the metric, see "When a card asks" below.

`marks/table.js` has tables and bars, `marks/histogram.js` bars over a range of values, `marks/graph.js` boxes with arrows.
Keep a drawing in `web/marks`, as a function of data and size that knows nothing of the server or the state.
`core/choice.js` is a row of buttons of which one is chosen. `core/evidence.js` shows lines of the debug log, and every way
through the numbers should end there.

When neither card fits, `core/card.js` gives the frame. Call `card({id, title, question, metrics, onTable, onAgain})`, put
the drawing into `plot`, and use `tell`, `note`, `loading` and `fail`. For a canvas, `paint(name)` in `core/style.js` gives a
colour as a value and `onTheme` says when to paint again. Give every error to `fail`, which goes through `core/trouble.js`.
An error of the server or a server that is gone is then one message at the top with one button, and any other error stands in
the card. `whileLoading` of `core/card.js` marks what loads after a moment, and says it in words after a second. A plot with a time axis takes its scale from `timeScale` and calls
`follow` of `core/window.js`, so that one moment stands at one place in all plots and the mouse does the same everywhere.

Lists come from `table(run, name, {search, sort, start, size, where, from, to})`. `sort` is a column, with a minus in front
for the other way.

## The figure of a card

The button Export gives the figure that `vine_report --export` makes. A card and its figure are one thing with one id, one title and
one question, and the id is what a person types after `vine_report --debug-logs RUN --export -f`. So give a new card a short id that says what it
shows, such as `host-use`. The button is there when `FIGURES` in `figures/charts.py` has an entry with the id of the card.

1. Put its words and its questions into `charts.json` and add a `figure` with its id, and a `row` with a height for each of its rows. `rows` can be a function of the answers, as on the page, and then `row_ids` names the rows that there can be. A chart without a time axis names a function of `figures/draw.py` in `draw`, and the table for the csv file in `data`.
2. Give the small choices of the card in `choices`, each with the name that it has in the address, as objects of value and title in `charts.json`. The first value is the one that is chosen at the start. `vine_report --debug-logs RUN --export -f host-use:lost:name` takes them in this order.
3. Take names and colours from `style.json`. When two colours of one plot are nearly the same in a grey print, give one of them a texture in `print` there. The red of failures is a bit darker in print, for the same reason.
4. Name in `replaces` the chart of the old export, if there was one. The button, the command, its list and the tests find the rest by themselves. `tests/test_figures.py` compares ids, titles, questions, choices, words, colours and numbers of all cards with those of the figures. A card that has no figure stands in `NO_FIGURE` there.
5. Look at it with `vine_report --debug-logs RUN --export -f ID -w one -t png` and with `-w two`, on a run that went well and on one that did not.

A card that is made with `card()` itself gives `run` to it, like the others do. Without it there is no button.

## More forms, first used by the pages about workers and data

* `rows` of a chart over time can be a function of the answers. When it gives an empty list the card has only its sentence, which is better than an empty plot.
* `unit` of a row is for values that are no counts. `core/units.js` has `bytes`, `speed`, `seconds` and `share`, each with the axis, the texts beside it, and the way in which the tooltip writes a value.
* `pictureCard` of `core/picturecard.js` is for a picture over time whose height is no number, such as the machines below each other. It has the axis, the pointer, the keys and the window of the other plots. The top of the file says what the chart has to give.
* A small choice of one card stands in the address as `pick=card.choice:value`. `buttons` in `core/more.js` draws the buttons, `picked` in `core/state.js` reads the choice, and `again: ["pick"]` asks or draws again after it. A choice that is not known is the first one.
* `byWorker` of `views/workers.js` is a picture of one quantity of the metric `worker_map`, with a row for each worker. `marks/heatmap.js` draws the cells for it and for the machines over time.
* `oneByOne` of `views/inorder.js` is a card with every value of some quantities in the order in which they came, and `panel` there is one such picture. A dot opens its task or file.
* `first` in `core/more.js` shows the first rows of a long list. `inLog` of `core/evidence.js` opens lines of the debug log below a row, on every page.
* `shade` and `key` in `core/ramp.js` are for amounts as colour. One colour of `style.json` gets paler toward the ground, so no second table of colours is needed.
* `room` of a chart is about how high its card will be, in pixels. It holds the place until the first numbers come, so that only the cards that will be on the screen ask first.
* `core/names.js` cuts names of machines so that the part that differs stays.

## When a card asks

`core/asking.js` does this for both kinds of card.

* All cards of a page stand below each other. Those on the screen ask for their numbers first and the others when they come near, so a long page is as fast as the part of it that is seen. `room` is about how high a card will be before it has its numbers.
* A question that is no longer needed is given up. The server cannot stop to work on it, so while the window is dragged, or a key or the wheel goes on, the cards draw the numbers that they have and ask when the hand rests for 150 ms or lets go. Whatever moves the window in small steps calls `hold` and `release` of `core/window.js`.
* `data-seen` on the html element counts the cards on the screen that wait, and `data-busy` counts all work. The tests and the measuring wait for them. Work outside of a card calls `busy(1)` before and `busy(-1)` after it.

The server keeps what does not depend on the window. A metric writes `result.once(name, make)` around it, and `SOON` and
`LATER` in `server/runs.py` name the metrics that are made for the first time right after a run was opened.

A run with 100,000 attempts and transfers or more also has the answers for the first screen of each page in a file beside its
tables. They are made while the log is parsed. `first=` in the decorator of the metric names them, and `docs/develop.md`
shows how. Every card needs it. Only cards whose answers are quick in the largest runs go
without it, and these stand in the list `quick` in `tests/test_web.py`. A test there fails when the two do not agree.

## The filter

The filter is `where` in the state, `{category: ["a", "b"]}`, and stands in the address. `core/filter.js` shows it, and the
metric `choices` says which values there are in the window. A name in the filter has to hold, and one of its values is enough. A
card does nothing for it. It asks with the part of the filter that its metric has, and the rest is named in a note above the
chart, so that no number looks limited when it is not. Where only some of the metrics of a card have a filter, the others give `what`, which is the name of their numbers in that note, and a test looks for it. A value in a table that a reader may want to see alone is a button
that calls `change({where: ...})`.

## Links to one thing, and what stands beside the page

`core/open.js` makes them. They are for every place that names a task, a worker, a machine or a file, on every page.

* `link(kind, number, text)` gives a link that opens a `task`, a `worker` or a `file` by its number in the tables, or a `moment` in seconds. Without a text it writes the number, and without a number it gives the text alone. `fileLink(file, name)` cuts a long name. A machine has no number, so `machineLink(host, text)` takes its name.
* `rows(list, where, text, window)` gives a link to the rows of a table, for example `rows("transfers", {result: ["failed"]}, "5,666 failed")`. `list` is a name in `LISTS` of `lists.py` and `where` names its columns, where `{from, to}` in the place of the values takes a range of numbers. A list can also be sorted by the lengths in `LENGTHS`, and `found_rows` there says what a number in the search means in each list. A link has to open exactly the rows that its number counts, and a browser test clicks all of them to see that. A number that counts what ended in the window gives `ended`, since the list has what touches the window without it.
* A link that shows the whole run says so while a time range is chosen, and `core/open.js` adds these words.
* `cardLink` gives a link to one view of a page. The rules in `insights/rules.py` name the `card` that answers a problem, and the text of the fact has a link to it.
* `rich(text, hosts, told)` of `core/terms.js` makes links of the tasks and machines in a sentence, and gives the words of TaskVine their meaning at the pointer. A new word that a reader may not know gets a line in `TERMS`, and the help of each card that uses it explains it by itself.
* `leads` of a chart is a list of `[list, where, text]`, and the card ends with a sentence that opens these rows, for example `[["attempts", {result: ["failed"]}, "failed attempts"]]`. Give it to every card that counts failures, workers that left, or errors, so that each of them leads to its lines.
* `pageLink(name, text, window)` gives a link to another page, or nothing when there is no page of this name yet.
* `inLog(run, places, signal, text)` of `core/evidence.js` gives a button that opens the lines of the debug log right below it. `places` is a list of `{label, line}`, and a line that is not known is left out. Every row that stands for an event in the log ends with it, under the head `LOG` of `views/words.js`.
* `to(patch, {card, ...attributes}, text)` is what all of them are made of, a real link with the address that the page has after the change. So a new tab and the middle button work, and only a plain click stays in the page. Nothing that changes the page or opens a thing is a button.
* `follow` of `core/window.js` opens the moment after a click in every plot over time, so a new time chart has it already. A plot with things that can be opened gives `follow` its own function as the last argument. It gets the place of the click and gives a function that opens what is there, which `follow` calls when no second click came. Take the place from it and not from the event, because the browser rounds the place of a click down on a scaled display, and the tooltip told of the exact one.
* `nowLine(height)` and `markNow(plots, x)` of `core/timecard.js` draw the line at the open moment. A `part` of a time card only has to have the line as `now`.

What is open is `open` in the state, like `task-3504`, `machine-node017.example.org` or `moment-4000`, and `views/side.js` shows it beside the page. This is the only place where details of one thing stand, so a card never has a panel of its own. A number of
a session is not the number of a worker. Lists have the column `worker` beside `session` for the link.

## The focus and the keys

* `put` of `core/dom.js` draws the content of an element anew and keeps the focus. It finds the new button by `data-key`, so give one to every button, link and plot that is drawn again.
* The panel takes the focus when the keyboard opened it, and `focusBack` brings it to the old place when it closes. Who goes on with the mouse keeps the focus where it is.
* Escape closes what lies on top. Whoever uses it calls `preventDefault`, and then the panel stays open.
* What the mouse and the keys do stands in `core/gestures.js`, which is the list behind the small button at the top. A new gesture gets a line there. `gestures()` gives the button, and it can stand in any bar.
* A press beside something that is open only closes it, and `core/clicks.js` keeps this click from the plot below.
* When the server does not answer, `whenBack` of `core/trouble.js` asks every 3 seconds, and then the cards, the axis, the facts, Compare Runs and the list of runs ask again by themselves.
* `core/clicks.js` has what a click does on every page. The second half of a double click on a link or a fact does nothing, a row whose first cell is a link opens it from everywhere, and a dotted word tells its meaning. It also makes a legend, a choice and a row of a table one stop for Tab, with arrows inside. A new group of that kind gets its place in `GROUPS`.
* `core/misfits.js` says what the address asks for and the run does not have. A new name in the state that can be out of place gets its sentence there.

Numbers of tasks, workers, files and lines that are a name go through `id` of `core/format.js`, which writes them without
separators, so that a reader can search for them in the log. Counts go through `count`.

`marks/small.js` draws the few small plots beside the page and in Compare Runs. `views/words.js` has the words for how an attempt
ended and why a worker left, with their colours, so that all lists say the same.

## Overview, the tables and Compare Runs

* Run begins with the headline and Task Execution Details. Its other views are the cores, attempts and workers over time, the critical path, all facts with everything that the log has about them, all main numbers as a table, and the other checks, which are those that found nothing. Beside the picture stands the bill, see below. The facts come from the metric `conclusions`, which also says of every rule whether it found nothing or could not judge. A rule that needs more than the log has says so, and the page never calls such a run healthy.
* Manager Time is there only for a run with a performance log beside its debug log, which `performance` in the answer of the run says. Its parts are shares of the real time and never scaled to fill it, so what no counter has is its own part, not recorded. Where a counter has more than fits between two rows, the first of them was written in the middle of a part, and `metrics/performance.py` joins it with the next.
* A fact is a title that is itself a statement, its share of the core time or of its own kind, and one sentence with at most three numbers. Below it stand the `details`, the lines of the log and the links, one of them to the chart that it belongs to. It never says why something happened, what to do, or what would have been. A test reads the texts of all rules and fails on words of guessing.
* A word for a state, a reason or a time agrees with the code of TaskVine that writes the line. It has one place, which is `style.json` for names, `core/terms.js` for meanings, and `core/names.js` for values of tables. What is worked out and stands in no line of the log says so in `about` of its card.
* A card with numbers of the whole run gives `whole: true` in `ask`, so that it does not follow the window and is not asked again. While a window is chosen the card says that it is about the whole run. A card of which only a part follows the window has its own sentence in `whole`.
* `here(result)` of `core/window.js` ends a sentence such as No transfer ended. It names the filter too, unless the metric does not follow it. Without this the sentence would be read as one about all machines.
* `core/export.js` keeps the files that are being made for each card, so they are still in its list after a look at another page.
* The tables are in `LISTS` of `views/explorer.js`. Each has the `page` of its subject, whose menu names it below the charts, and it stands in the place of the charts while `find` of the state names it. An entry there has its columns, the columns to choose from, and the lines of the log of a row. The server sorts and searches, and it keeps the last orders of a run, so the next rows, which come while the reader scrolls, cost almost nothing. Names of other tables are only joined to the rows that are shown, since a run can have 45 million transfers. A list that is new needs an entry in `LISTS` of `lists.py` too. The search finds a value by the word of the page too, which `WORDS` there and in `core/names.js` take from `style.json`. When the next rows do not come, the list keeps those that it has and goes on below them. Its place is kept for the way back and for a reload, and another order or choice begins at the top.
* A column of a list is one entry in `columns`, for the table `sessions` for example `num("Hottest", "hottest", v => v === null ? "" : level(v))`. `num(title, column, cell)` is for numbers, and without `cell` it writes a count. `word(title, column, most)` is for texts and cuts them after `most` letters. The server sends all columns of the table already. A cell that shows more columns than its own needs an entry in `BESIDE`, so that the list says only what really is the same in every row.
* Compare Runs asks `/api/v2/compare`, and `compare.py` does all of the arithmetic. It compares shares and rates and not totals, so that runs of very different size can stand side by side, and the largest differences come first. The menu lists the other runs, and while none is chosen the page has them with their pictures. Both runs are drawn on one scale of time, and what is equal in both goes into one sentence.
* The list of runs is `views/runs.js`. Each ready run has its `picture`, the cores in each state in percent of the most connected cores, which `parse.py` works out once and `marks/picture.js` draws. The server has logs below 100 MB read from its start on and when the list is opened, by the processes of `server/ahead.py`, and a larger one waits for a click.
* The details of a task, a worker, a machine and a file come from `server/details.py`, and the state of a moment from the metric `moment`. Both send how many rows there are in all when they send only the first ones.

## The axis at the top

`core/strip.js` puts it together. It stands on every page that follows the window and always shows the whole run, so it asks its questions once, and again only for another filter. A double click on it makes half of the time fill the charts, as on a chart.

* `marks/lanes.js` draws the lanes, which are listed in `LANES`. The first has the cores in each state, in the colours of Task Execution Details, so its area is the bill of the run over time. Below it are the tasks that waited in the queue, the failed attempts (Failed attempts) and the unplanned ends of connections (Disconnects). Each lane has a scale of its own, and the smallest mark of an event has 3 pixels. Unplanned are the groups `lost`, `closed`, `stopped` and `unknown` of `ends` in `style.json`, and the tooltip has the number of each group.
* The tooltip says when the connections cannot follow the filter. The attempts are those of the workflow, unless the filter names a kind.
* `marks/engine.js` has the one worker of a run that holds the attempts and paints.
* `core/grips.js` is the frame with its two handles, for the mouse, a finger and the keys. `movement` and `step` of `core/window.js` make one step for the back button out of many small changes.
* `core/typed.js` has the two fields that open with a click on the words, and `core/readtime.js` reads what is typed.
* `clock` in the state makes the time marks of all charts say the time of the clock. A chart has nothing to do for it but to give the run to `timeTicks` and to draw again when `clock` changes. `stamp(t, step)` of `core/format.js` writes every moment on the pages in the time that was chosen, and `duration` writes a length of time. So a view never asks for `clock` itself. A sentence of an insight names its moments in the column `moments`, and `stamped` puts them into the text. Figures have the time since the start.
* What is typed counts when the reader goes on somewhere else, if it is a range. An end before the start is refused and never turned into another one.

## The timeline

`metrics/timeline.py` packs every attempt of the run into bytes, once. `marks/timeline_worker.js` holds them beside the page
and paints, and `marks/timeline.js` has the steps as functions without a document, which the tests call too.

* `follow` of `core/window.js` has the gestures of every chart over time. A drag always moves what is shown, and never chooses a range, which is a drag on the axis at the top or a drag with Shift. Ctrl and the wheel zoom around the pointer, a double click makes half of the time fill the plot, and two fingers enlarge what is between them. The button Whole run goes back, and so does a zoom out that reaches the whole run. A plain wheel belongs to the page, or to the rows when they are enlarged.
* `lanes` in the state is the enlarged part of the rows, as two places in the cores of all rows. Then the rows are those of the whole run and keep their places while the time moves, and a core can get 48 pixels high. Another order or filter ends it, since its places mean other rows there. A figure always has all rows.
* Every pixel stands for the same core time. A pixel column of a row is divided among the states by the core time that they have there, and what does not come out even goes along to the next column. So the coloured area is the core time, and neither the order of the attempts nor a smallest width decides what is seen.
* A row is a core as long as each core has 3 pixels. Else it is a worker, else a machine, else several of them. The text above the picture says what it is.
* `rows` in the state is the order. In `compact` a new worker takes the first free row, so the shape on the right side is the number of connected cores. In the two others a row stays with its worker or its machine.
* The choice `timeline.colours` colours failed attempts by their reason, and its legend counts them. The picture is as high as the screen below the axis.
* A bar ends when its cores were free. The words at the pointer and the opened attempt say the end that is in the log, which can be a moment later.
* `attempt` in the state is the attempt that is open below the picture, with its lines in the debug log.

## A page

A page is an entry of `PAGES` in `web/main.js`. The name there is the one in the address, `title` is the word at the top, `views(run, facts)` gives its views, and `still` leaves out the axis for a page that is always about the whole run.

The menu in the margin at the right lists the views, which stand below each other on the page. It stays in sight, marks the view that is being read, and leads to each of them. This is software for scientists, so nothing of a page waits behind a click. `viewsOf(run, needs, list)` of `views/page.js` makes the list out of cards, `viewOf(spec)` makes one, and an entry with only a `head` is a heading in the menu. On Tasks, Workers and Data a fact is an entry below the view that it is about, and it leads to its text on Run. The view that somebody went to is `card` in the state, so it stands in the address and Back leads to the place before. Without it the page begins at its top. Below 980 pixels the menu is one field.

| page | views, from the top to the bottom |
|---|---|
| Overview | Task Execution Details, Cores, Attempts and Workers over Time, Critical Path, Key Findings, Run Statistics, Rules and Log Checks, and with a performance log Manager Time. Table Manager Messages |
| Tasks | Attempt Outcomes, Queued Tasks and Idle Cores, Task Categories, Task Time Distributions, Execution Time by Submission Order, Attempts per Task, Workflow Progress, Attempts over Time, Recovery Tasks and Libraries, File Dependencies between Categories, Task Dependencies, Connected Task Groups. Tables All Tasks, All Attempts, All Queue Waits |
| Workers | Machines, Machine Usage over Time, Running Attempts and Attempts Waiting Retrieval by Worker, Worker Arrivals and Departures, Worker Lifetimes, Worker Reconnections, Workers Lost Together, Idle Cores, Worker Resources, Worker Disk Usage. Tables All Workers, All Connections, All Libraries |
| Files | Transfer Volume by Route, Transfer Rate over Time, Most Transferred Files, Transfers by Machine Pair, Transfers by Machine, Incoming and Outgoing Transfers by Worker, Cache Usage over Time and by Worker, Temporary File Replicas, Lost Files, File Size and Speed Distributions, File Sizes and Lifetimes by Creation Order, Manager Transfers and Worker Response Times. Tables All Files, All Transfers |
| Compare Runs | one view for each other run |

## The bill

The area of Task Execution Details is core time. Pressed together it is one column, and `views/bill.js` draws that column beside the picture on Overview, as high as the picture. Each part has its share, its name and its core time, and below it the facts that cost this kind of core time, by `PART_OF`. Facts about something else stand below, under Besides the core time. The numbers are those of the metric `core_states` and follow the time range and the filter. The facts are about the whole run, and a line says so while a part is chosen.

A click on a part shows only this part in the picture, and a second click all of them, as in every legend (`core/legend.js`). With Ctrl, Cmd or Shift a click takes one away or brings it back.

A chart has one place. A chart that says nothing for a run is one sentence. So there are no bars of attempts when 99% of the tasks were sent once and no picture of the disks when less than 1% of each was in use.

`missing(run, needs)` of `views/page.js` says what a whole run does not have, such as a worker. The page then has this sentence alone. It reads `counts`, which the answer about a run has, so nothing else is asked.

The header of a card has its title, Export and a circled i. Tables stand on the card below their chart, so nothing has to be clicked to be seen. The numbers of every step of a chart over time are in the tooltip and in the csv file of Export. Export and the explanation are made with `popup` of `core/popup.js`, which closes with Escape, with its button and with a click beside it. The question of a card stands in the explanation, and the sentence above the title is `tell`. Nothing opens or closes inside a card, and nothing explains a button.

What a page shows is in the state of `core/state.js`, which is the address. Read it with `state()`, change it with
`change({...})`, and hear of changes with `listen`. A new kind of choice needs a name in `EMPTY`, `fromSearch` and
`toSearch`. Use `"replace"` for small steps, so that the back button goes back over whole choices.

## Words

One thing has one name on all pages, in the figures, in Compare Runs and in the summary in the terminal. Values of a table get
their name from `style.json`, and `test_one_thing_has_one_name` in `tests/test_texts.py` looks for the old words.

| thing | its names |
|---|---|
| how an attempt ended | succeeded, failed, result not retrieved, not finished |
| how a task ended | succeeded, failed, result not retrieved, not finished |
| result not retrieved | the manager never took a result, for example when the workflow cancelled the task |
| worker | a process on a machine, which can connect more than once |
| connection | from the moment when a worker connected until it was gone |
| lost | a connection that broke, or a file that no worker has any more, and never core time or an attempt |
| closed by the manager, ended by the worker | the other ends that were not planned, grouped in `ends` of `style.json` |
| unplanned end | an end that is lost, closed by the manager, ended by the worker, or without a reason in the log |
| machine | the name that a worker gave, and one machine can have several names |
| address | where the log compares two workers by address, which the texts say with this word and never with machine |
| time range | the time that the reader chose, and a step is one of its equal parts in a chart |
| replication copy | a copy that the manager ordered to have more of them |
| dispatched, not started | the manager sent the attempt, and the worker has not begun it |
| waiting retrieval | the attempt ended, and the manager has not taken its result yet, as in `WAITING_RETRIEVAL` of TaskVine |
| forsaken by the worker | the worker gave the task back before it ran, as in `FORSAKEN` of TaskVine |
| worker disconnected | the connection ended before the attempt did |
| nonzero exit code | the command ended with a status that is not 0 |
| replication, task inputs | why a file was moved, for more copies of it or because a task at that worker needs it |
| critical path | the steps from the last task that ended back to the start, where each one began when the one before it ended |

The title of a card is a noun phrase in title case that is clear without the page around it, such as Transfer Volume by Route and never Data. The names of TaskVine come first.

`here()` of `core/window.js` writes `in this run` or `in this time range`. `howEnded` of `views/words.js` says how attempts
ended, and `unplanned` how connections did. The label of `idle` in `charts.json` is the name of the split of the idle cores.

One thing also has one number. `tests/test_agree.py` asks all metrics and lists that show the same thing, for random time
ranges and filters. A new card with a number that stands on another card gets a line there, and a number that counts
something else gets another name. An event at the end of a time range belongs to the next range, except at the end of the
run, which `inside` and `open_connections` of `metrics/core.py` decide.

## Look

* The page is white, the menu is a quiet grey, and cards have no frame. Only data has a colour.
* Blue is work that succeeded, red is work that was lost, amber waits for the manager and for nothing else, purple is recovery, green moves data, mauve is an attempt whose result was not retrieved, grey is idle, and a dashed dark line is a limit. The same meaning has the same colour on every page and in every figure.
* The blue is steelblue, `#4682b4`, and `opacity` in `style.json` says how much of it there is. `colours.py` mixes it with the card once, and the pages, the painted timeline and the figures all take the mixed colour. Nothing else is see-through, so no line of a grid shines through a mark. It means success, so cores that are merely in use, as in the first lane and in Machine Usage over Time, have `neutral`.
* Dark mode has steps of its own with the same hue. They are chosen and not computed, so that the failures carry as much weight as on a light card.
* Words on a mark take the colour `on-` and its name, such as `on-success`, which is white or nearly black, whichever is easier to read.
* What hurts a run has a strong colour and what does no harm is grey. There are three colours for losses, and more could not be told apart. So one plot has either attempts or workers, never both, and a word has the same colour on every page. For workers `failed` is lost, `failed-2` is closed after failed transfers, and `failed-3` is no heartbeat. A worker that asks to leave or is told to disconnect is `harmless`. Attempts by their reason have `failed` for a worker that was gone, and `reason-start`, `reason-fetch` and `reason-exit` for given back, result not fetched and a status other than 0.
* Two kinds of one colour that stand in one legend are told apart by stripes, with `"hatched"` as the third word in `style.json`.
* Groups with an order, such as one copy, two copies and more, are steps of one colour from pale to full. `transfer-low` and `transfer-mid` are the steps of `transfer`. The word `"edged"` in `style.json` draws a line in the full colour around a paler step, since the palest one is hard to see on the card.
* Give a new word a name and a colour in `style.json` under its metric. Every colour of a mark has a contrast of at least 3 to 1 on its surface, `#ffffff` and `#16181b`, except `idle` and `other`, which only fill the rest of an area up to a line and stay pale so that the failures stand out, and two colours of one panel can be told apart by people who do not see red or green. `tests/test_colours.py` measures it.
* The sentence of a card is the largest text and states the fact. The title below it is small and names the thing. Use the words of the summary in the terminal.
* Sentences take their numbers from `core/format.js`, so that they read well for none, one and all. `some(1, "task")` is 1 task, `partOf(3, 3, "task")` is All 3 tasks, `often(2)` is twice, `within("less than 10 ms")` is within 10 ms, and `list` puts the last comma as an and. The number of a line, a task or a worker is a name and goes through `id`. What became of a connection is `gone` in `views/words.js`, and what a value of a table is called is `called` in `core/names.js`, the same in lists, choices and the filter.
* Numbers stand in the legend, not in the picture.
* A bar is at least 3 pixels wide, so that one short bucket cannot hide the largest event. Its number and its time stay as they are.
* One axis for each plot. Two units are two rows.
* The typeface is Fira Sans, which comes with the package in `web/fonts`. It is narrow, so the long names and the many numbers of a log fit. There are three sizes of text in `style.json`, 22 for the sentence, 15 for reading and 13 for what belongs to a chart or a table, and two weights, 400 and 600.
* Everything in a card begins at its left edge, the title, the sentence, the legend and the first column of a table. A legend has a row of its own below the title of its plot. Only plots over time have their labels left of a common edge.
* A table is as wide as its card. Numbers stand at the right of their column and words at the left. A head sorts its table, `colour` and `about` of a column explain it in the head, and the rows come in steps while the reader scrolls. `bar` in `marks/table.js` becomes two columns, so all bars of a column have one length for the same value.
* All buttons, lists and fields are 28 pixels high and have the border `control`.
* A long name is cut in the middle by `brief`, and a name of a machine at its beginning by `tail`. Two different names of one card never look alike. `grid` sees to it by itself, and a picture takes its labels from `shortNames` in `core/names.js`. The whole name is the title of the element, and a click on it in a list shows it.

## Tests

```
python -m pytest tests/test_web.py tests/test_server.py        # with VINE_REAL_LOGS also the two real runs
npm run test:web                                                # the modules, then the pages in a browser
```

`tests/web/numbers.mjs` gives the cards to the tests. It finds what `views/workers.js` and `views/data.js` export by
itself, and in `views/tasks.js` every card with `draw`. A chart over time in `views/tasks.js` has to be named there, and
so has a card in any other file. Compare the numbers of a new card with the summary in `tests/test_web.py`, or count
them again from the tables when the summary does not have them. Then look at the page in light and dark, 390, 1440 and
1920 wide, with a run that went well and one that did not.

## Little data, paper and wide screens

- A row of a time card without any value is one line with its sentence `nothing`, without axes. Its legend stays only while one of its lines is switched off. Counts have marks only at whole numbers. A histogram whose values lie in one bar is a sentence.
- Bars are at most 24 pixels wide over time and at most 60 in a histogram.
- A print has all views of the page. Before it every card draws itself for the width of the paper, so a new kind of card has to give its paint function to `printing`.
- Times of attempts and waits are those of workflow tasks, unless the filter names a kind.
