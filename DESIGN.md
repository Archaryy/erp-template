# Design direction

How this ERP should look and why. Change this file first, then the styles in `static_src/input.css`.

**Reading this as:** an office tool for people who use it all day, in a calm "well-kept filing cabinet" style.
**Dials:** ENERGY 1, RHYTHM 2, MOTION 1 (hover only).

| Choice | Reason |
|---|---|
| **Folder tabs** for the modules; the open one has the colour of the page | The one motif of this design: you always see which drawer is open |
| **The company's own colour** for the top bar, main buttons, links and the marker under the open page. Dark petrol until a company picks one | A template should look like the company that uses it |
| **Green, amber and red only for status** | Colour then always means something. "Active" stays grey, because it is normal |
| **Public Sans**, stored in the project | Drawn for forms and official pages; digits line up in columns; works offline and looks the same on every computer |
| **Thin lines, no shadows**, 4 px corners | Tables and documents do not need to float |
| **The dashboard starts with what needs attention**, then figures without boxes | The question in the morning is "what must I do?", not "how many modules are there?" |
| **Light theme only** | People compare the screen with printed documents, and logos are made for white |

**Rules**
- One main button (`btn-primary`) per block; everything else is `btn-secondary` or a link.
- Text has a contrast of at least 4.5 to 1. Never colour alone: a status also has a word.
- Everything works by keyboard, with a visible outline. On a phone, buttons and fields are at least 44 px high.
- An empty list says so, and offers to clear the filters when those are the cause.
- No invented numbers, no decorative icons, no moving parts.

Checked against the [antislop](https://github.com/miqdadbadjuber/anti-slop) rules for interfaces.
