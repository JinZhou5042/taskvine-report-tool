"""The scanner in plain Python.  It is slow and simple, and says what the C scanner in the folder c has to do.

A message is a line with a time stamp and all lines without one that follow it.  No line can take more with it than its
own message, whatever it says.  These are the rules for that.

    When no rule fits a message with all its lines, its first line is read alone, and the others are unknown.
    A block, which is a message of several parts, is open until its end, or until any known message that is no part
    of it.
    Raw text goes over a line with a time stamp only when its length is proven by what stands behind it.
    A line with an impossible time has no time stamp.

What ends too early or has a wrong length is counted in broken.  The functions have the names of those in C.
"""

import dataclasses
import os
import re

import numpy as np

from . import witness
from .rules import ANY_BLOCK, DTYPES, NO_BLOCK, NO_INT, NO_RAW_TEXT, OPENS, PLACES

HEADER = re.compile(
    rb"(\d{4})/(0[1-9]|1[0-2])/(0[1-9]|[12]\d|3[01]) ([01]\d|2[0-3]):([0-5]\d):([0-5]\d|60)\.(\d\d) "
    rb"[^\n/]*?\[(\d{1,9})\](?:<child:\d+> ?)?([A-Za-z0-9_.-]+):(?: |\Z)"
)
TALK = re.compile(rb"(tx to|rx from) [^\n(]*\(([^\s()]+)\):(?: |\Z)")
ABOUT = re.compile(rb"[^\s(]+ \(([^\s()]+:\d+)\) ")
INTEGER = re.compile(rb"-?\d{1,18}\Z")
DECIMAL = re.compile(rb"-?\d{1,18}(\.\d{0,18})?\Z")
WORD = re.compile(rb"[^ \t\n\r\f\v]+\Z")
ADDRESS = re.compile(rb"[^ \t\n\r\f\v()]+:\d+\Z")
JUMP_BACK, JUMP_AHEAD = 1000000, 600000000  # microseconds
NO_END, WRONG_LENGTH, TWO_VALUES = range(3)  # what can be wrong with a message of several parts
# Unknown lines that are written down, and after them the first ones of each known word
MAX_KEPT, MAX_KEPT_OF_A_WORD = 2000, 3
PLAIN, RX, TX, ABOUT_WORKER, DNS = range(len(PLACES))


def day_number(year, month, day):
    """Days since 1970, for any numbers."""
    year -= month <= 2
    era = year // 400
    of_era = year - era * 400
    of_year = (153 * (month + (-3 if month > 2 else 9)) + 2) // 5 + day - 1
    return era * 146097 + of_era * 365 + of_era // 4 - of_era // 100 + of_year - 719468


def starts(lines):
    """Where each line begins."""
    out, at = [], 0
    for text in lines:
        out.append(at)
        at += len(text) + 1
    return out


@dataclasses.dataclass
class Block:
    """A message of several lines that is not at its end.  A process has at most one."""

    kind: int
    row: list
    stored: int
    subsystem: bytes
    raw: tuple = None  # rule, column and length of the raw text that comes as the next message


class Scanner:
    def __init__(self, rules, columns, limits):
        self.rules, self.columns = rules, columns
        self.text_limit, self.raw_limit, self.message_limit, self.index_step = limits
        self.lookup = {}
        for number, rule in enumerate(rules):
            self.lookup.setdefault((rule.where, rule.word), []).append(number)
        self.rows = [[] for _ in columns]
        self.rule_lines = [0] * len(rules)
        self.strings, self.addresses = {}, {}
        self.sessions = []
        self.blocks = {}  # the open one of each process
        self.last, self.jumps, self.processes = None, [], {}
        self.unknown, self.unknown_lines, self.cut_lines, self.lines = [], 0, 0, 0
        self.broken, self.broken_count = [], 0
        self.suspects = [0] * len(rules)  # unknown lines that begin with a known word, at the first rule with this word
        self.witnesses = [0] * len(witness.WITNESSES)
        self.rise = self.fall = None  # the last step ahead of a second or more, and the time from which the clock fell

    # Values

    def intern(self, text):
        return self.strings.setdefault(text, len(self.strings))

    def session(self, address, line, new=False):
        key = (self.process, address)
        if new or key not in self.addresses:
            self.addresses[key] = len(self.sessions)
            self.sessions.append((self.intern(address), self.process, line))
        return self.addresses[key]

    def rule_with_word(self, where, text):
        """The first rule of a message that begins with the same word."""
        return self.lookup.get((where, re.match(rb"[^ \n]*", text).group()), [None])[0]

    def find_rule(self, where, text, session=-1):
        """The first rule that explains the text, with its fields."""
        word = re.match(rb"[^ \n]*", text).group()
        block = self.blocks.get(self.process)
        for number in self.lookup.get((where, word), []) + self.lookup.get((where, None), []):
            rule = self.rules[number]
            texts, types, into = rule.texts, rule.types, rule.into
            other = block is None or into not in (ANY_BLOCK, block.kind) or where == TX and session != block.row[3]
            if into != NO_BLOCK and other:
                continue
            if not text.startswith(texts[0]):
                continue
            at, values = len(texts[0]), []
            for i, t in enumerate(types):
                following = texts[i + 1]
                if i == len(types) - 1:
                    end = len(text) - len(following)
                    if end < at or not text.endswith(following):
                        break
                else:
                    end = text.find(following, at)
                    if end < 0:
                        break
                value = text[at:end]
                if (
                    t == "i"
                    and not INTEGER.match(value)
                    or t == "f"
                    and not DECIMAL.match(value)
                    or t == "s"
                    and not WORD.match(value)
                    or t == "w"
                    and not ADDRESS.match(value)
                ):
                    break
                values.append(value)
                at = end + len(following)
            else:
                if at == len(text):
                    return number, values
        return None

    # Rows

    def add_row(self, kind, row):
        self.rows[kind].append(row)

    def close_block(self):
        block = self.blocks.pop(self.process, None)
        if block and block.stored:
            self.add_row(block.kind, block.row)

    def note_broken(self, line, what):
        """Something is wrong with the message that began at this line."""
        self.broken_count += 1
        if len(self.broken) < MAX_KEPT:
            self.broken.append((line, what))

    def store_fields(self, rule, values, line, row):
        """Puts the fields of a message into a row, and gives those columns where another value stood already."""
        changed = []
        for t, column, value in zip(rule.types, rule.columns, values):
            if column < 0:
                continue
            old = row[column]
            if t == "i":
                row[column] = int(value)
            elif t == "f":
                row[column] = float(value)
            elif t == "w":
                row[column] = self.session(value, line, rule.opens == OPENS.index("worker"))
            else:
                row[column] = self.intern(value[: self.text_limit])
            is_blank = old != old if self.columns[rule.kind][column] == "f" else old == self.blank(rule.kind)[column]
            if old != row[column] and not is_blank:
                changed.append(column)
        return changed

    def blank(self, kind):
        """A row without values."""
        return [NO_INT if t in "li" else float("nan") if t == "f" else -1 for t in self.columns[kind]]

    def store_message(self, number, values, line, session):
        """Does what the rule of a message says.

        The message is a row of its own, or a part of the open block, or it opens one.
        """
        rule = self.rules[number]
        block = self.blocks.get(self.process)
        self.rule_lines[number] += 1
        # No part of the open block, so that has lost its end.  What the layers below say in between closes nothing
        if rule.into == NO_BLOCK and block and block.subsystem == self.subsystem:
            self.note_broken(block.row[0], NO_END)
            self.close_block()
        if rule.into >= 0:
            for _ in self.store_fields(rule, values, line, block.row):
                self.note_broken(block.row[0], TWO_VALUES)
            if rule.closes:
                self.close_block()
            return
        row = self.blank(rule.kind)
        row[:4] = line, self.time, self.process, session
        if rule.into == ANY_BLOCK:
            row[4] = block.row[0]
        self.store_fields(rule, values, line, row)
        if rule.opens == OPENS.index("block"):
            if rule.into == NO_BLOCK:
                self.close_block()
            self.blocks[self.process] = Block(rule.kind, row, rule.stored, self.subsystem)
        elif rule.stored:
            self.add_row(rule.kind, row)
        if rule.closes:
            self.close_block()

    def note_unknown(self, line, offset, length, lines=1, where=None, text=b""):
        """A line that no rule explains.

        When a rule begins with the same word, the form of its message may have changed.
        """
        self.unknown_lines += lines
        alike = self.rule_with_word(where, text)
        if alike is not None:
            self.suspects[alike] += 1
        if len(self.unknown) < MAX_KEPT or alike is not None and self.suspects[alike] <= MAX_KEPT_OF_A_WORD:
            self.unknown.append((line, offset, length))

    # Messages

    def scan(self, path, size):
        with open(path, "rb") as log:
            data = log.read(size)
        first = self.lines + 1
        whole = data.endswith(b"\n") or not data
        lines = data.split(b"\n")
        if whole:
            lines.pop()
        offsets = places = starts(lines)
        # A log that was copied through Windows has a CR before the end of each line, which its first line shows.  They
        # are dropped before anything is read, since the length of raw text was counted without them too.
        if data[: data.find(b"\n") + 1].endswith(b"\r\n"):
            data = data.replace(b"\r\n", b"\n")
            lines = data.split(b"\n")[: len(lines)]
            offsets = starts(lines)
        self.lines += len(lines)
        self.data, self.texts, self.offsets, self.first = data, lines, offsets, first
        headers = [HEADER.match(text) for text in lines]
        for text, header in zip(lines if whole else lines[:-1], headers):  # the last line can be cut
            for number in witness.seen(text, header and header.end()):
                self.witnesses[number] += 1
        i = 0
        while i < len(lines):
            end = i + 1
            while end < len(lines) and not headers[end]:
                end += 1
            if not headers[i] or end == len(lines) and not whole:
                self.cut_lines += end - i
            else:
                end = self.read_message(headers[i], i, end, headers)
            i = end
        return first, places[:: self.index_step]

    def read_message(self, header, i, end, headers):
        year, month, day, hour, minute, second, hundredth, self.process = map(int, header.groups()[:8])
        self.time = ((day_number(year, month, day) * 24 + hour) * 60 + minute) * 60 + second
        self.time = self.time * 1000000 + hundredth * 10000
        if self.last is not None:
            self.check_clock(self.first + i)
        self.last = self.time
        first = self.processes.setdefault(self.process, (self.first + i, self.time, 0, 0))
        self.processes[self.process] = (*first[:2], self.first + i, self.time)
        start = self.offsets[i] + header.end()
        stop = self.offsets[end - 1] + len(self.texts[end - 1])
        text, line = self.data[start:stop], self.first + i
        talk = TALK.match(text)
        self.subsystem = header[9][:8]
        block = self.blocks.get(self.process)
        if block and block.raw and block.subsystem == self.subsystem:
            if self.read_awaited_text(header, block, text, talk, start, line, end - i):
                return end
        session, lines = self.session(talk[2], line) if talk else -1, end - i
        if talk and talk[1] == b"tx to":
            return self.read_sent(start + talk.end(), i, end, headers, session)
        found = self.find_rule_and_place(header, text, talk)
        if not found and lines > 1:  # its first line alone
            found = self.find_rule_and_place(header, text[: text.index(b"\n")], talk)
            if found:
                self.note_unknown(line + 1, self.offsets[i + 1], stop - self.offsets[i + 1], lines - 1)
                lines = 1
        if found:
            number, values, address = found
            self.store_message(number, values, line, self.session(address, line) if address else session)
            self.rule_lines[number] += lines - 1
        else:
            self.note_unknown(
                line, self.offsets[i], stop - self.offsets[i], lines, *self.find_place(header, text, talk)[:2]
            )
        return end

    def read_awaited_text(self, header, block, text, talk, start, line, lines):
        """The raw text that the open block waits for, which came as a message of its own.

        The end of the text can be missing, since blanks at the end of a message are not written.  Then it must not look
        like a message.  It is never longer, so the lines after it are something else.
        """
        (number, column, length), block.raw = block.raw, None
        if len(text) != length and (talk or self.find_rule_and_place(header, text, None)):
            self.note_broken(block.row[0], WRONG_LENGTH)
            return False
        if text[length : length + 1] == b"\n":
            mine = text.count(b"\n", 0, length + 1)
            self.note_unknown(line + mine, start + length + 1, len(text) - length - 1, lines - mine)
            text, lines = text[:length], mine
        elif len(text) > length:
            self.note_broken(block.row[0], WRONG_LENGTH)
        self.rule_lines[number] += lines
        block.row[column] = self.intern(text[: self.raw_limit])
        return True

    def find_place(self, header, text, talk):
        """Where the text of a message stands, what of it the rules see, and the address of its worker."""
        if talk:
            return RX, text[talk.end() :], None
        text = text.lstrip(b" ")
        about = ABOUT.match(text)
        if about and self.rule_with_word(ABOUT_WORKER, text[about.end() :]):
            return ABOUT_WORKER, text[about.end() :], about[1]
        return DNS if header[9] == b"dns" else PLAIN, text, None

    def find_rule_and_place(self, header, text, talk):
        """The first rule that explains a message, with its fields and the address of the worker that it is about."""
        where, body, address = self.find_place(header, text, talk)
        found = self.find_rule(where, body)
        if not found and where == ABOUT_WORKER:
            address, found = None, self.find_rule(DNS if header[9] == b"dns" else PLAIN, text.lstrip(b" "))
        return found and (*found, address)

    def check_clock(self, line):
        """The clock goes from last to time.

        When a line has a wrong time and the next one a right one, both steps are written down.
        """
        step = self.time - self.last
        if self.fall is not None and self.last >= self.fall:
            self.fall = None
        if step < -JUMP_BACK:
            if self.rise and self.time >= self.rise[1] - JUMP_BACK:
                self.jumps.append(self.rise)
            self.jumps.append((line, self.last, self.time))
            self.rise, self.fall = None, self.last
        elif step > JUMP_AHEAD or step >= JUMP_BACK and self.fall is not None and self.time >= self.fall - JUMP_BACK:
            self.jumps.append((line, self.last, self.time))
            self.rise = self.fall = None
        elif step >= JUMP_BACK:
            self.rise = (line, self.last, self.time)
        elif step < 0:
            self.time = self.last  # lines of two processes may be out of order by a moment

    def read_sent(self, at, i, end, headers, session):
        """Lines of one message to a worker.  Raw text inside may look like anything, so its length counts."""
        start, line_1 = self.offsets[i], self.first + i
        while True:
            stop = self.offsets[end - 1] + len(self.texts[end - 1])
            if at > stop:
                return end
            newline = self.data.find(b"\n", at, stop)
            line_end = stop if newline < 0 else newline
            text, line = self.data[at:line_end], self.first + i
            found = self.find_rule(TX, text, session)
            if not found:
                self.note_unknown(line, at, line_end - at, 1, TX, text)
                at, i = line_end + 1, i + 1
                continue
            number, values = found
            self.store_message(number, values, line, session)
            at, i = line_end + 1, i + 1
            column = self.rules[number].follows
            if column == NO_RAW_TEXT:
                continue
            length = text[text.index(b" ") + 1 :]
            length = max(0, int(length)) if INTEGER.match(length) else 0
            # The text is a message of its own, or it begins with something like a time stamp
            far = (
                self.end_of_raw_text(at + length, start, end, headers, session)
                if at > stop and length and self.first + i - line_1 > 1
                else None
            )
            if at > stop and not far:
                if column >= 0:
                    self.blocks[self.process].raw = number, column, length
                continue
            if far or at + length > stop:
                far = far or self.end_of_raw_text(at + length, start, end, headers, session)
                if far:
                    end = far
                    stop = self.offsets[end - 1] + len(self.texts[end - 1])
                else:  # the message was cut, or the length is wrong
                    self.note_broken(line, WRONG_LENGTH)
                    length = stop - at
            if column >= 0:
                self.blocks[self.process].row[column] = self.intern(self.data[at : at + length][: self.raw_limit])
            newlines = self.data.count(b"\n", at, at + length)
            self.rule_lines[number] += newlines
            at, i = at + length, i + newlines
            if at >= stop:  # nothing after the text, its last line is part of it
                self.rule_lines[number] += 1
                return end
            if self.data[at : at + 1] == b"\n":
                self.rule_lines[number] += 1
                at, i = at + 1, i + 1

    def end_of_raw_text(self, at, start, end, headers, session):
        """The end of the message when its raw text goes on over lines with a time stamp up to this place.

        That is so when the next part of the message or its end stands there.  Else no line after it belongs to it.
        """
        stop = 0
        while stop < at and stop - start < self.message_limit and end < len(self.texts):
            end += 1
            while end < len(self.texts) and not headers[end]:
                end += 1
            stop = self.offsets[end - 1] + len(self.texts[end - 1])
        if at >= stop:
            return end if at == stop else None
        at += self.data[at : at + 1] == b"\n"
        newline = self.data.find(b"\n", at, stop)
        return end if self.find_rule(TX, self.data[at : stop if newline < 0 else newline], session) else None


def scan(paths, sizes, rules, columns, store, limits, witnesses):
    scanner = Scanner(rules, columns, limits)
    file_lines, index = [], []
    for path, size in zip(paths, sizes, strict=True):
        first, offsets = scanner.scan(path, size)
        file_lines.append(first)
        index += offsets
    for scanner.process in list(scanner.blocks):
        scanner.close_block()
    chunks, at = [], 0
    for types, rows in zip(columns, scanner.rows):
        chunks.append([(at, len(rows))] if rows else [])
        for t, values in zip(types, zip(*rows)):
            data = np.array(values, DTYPES[t]).tobytes()
            os.pwrite(store, data, at)
            at += len(data)
    names = list(scanner.strings)
    return {
        "chunks": chunks,
        "rule_lines": scanner.rule_lines,
        "lines": scanner.lines,
        "file_lines": file_lines + [scanner.lines + 1],
        "jumps": scanner.jumps,
        "processes": np.array([(pid, *seen) for pid, seen in scanner.processes.items()], np.int64).tobytes(),
        "unknown": scanner.unknown,
        "unknown_lines": scanner.unknown_lines,
        "cut_lines": scanner.cut_lines,
        "suspects": scanner.suspects,
        "broken": scanner.broken,
        "broken_count": scanner.broken_count,
        "witnesses": scanner.witnesses,
        "index": np.array(index, np.int64).tobytes(),
        "sessions": np.array(scanner.sessions, np.int64).tobytes(),
        "string_ends": np.cumsum([len(n) for n in names], dtype=np.int64).tobytes(),
        "string_data": b"".join(names),
    }
