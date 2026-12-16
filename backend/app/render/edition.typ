// The PDF edition: a page the shape of a 10-inch e-ink tablet, set to be read
// on it without zooming. Pure black on white, rules instead of tints, and no
// colour carrying meaning: a 16-grey screen shows all of it.
//
// Placed before the book's text by pdf.py. Everything about the book arrives as
// data (book.json), never as markup.
#let book = json("book.json")

#let soft = luma(30%)
#let rule = 0.5pt + luma(45%)
#let title-font = ("Prociono", "Libertinus Serif")

#set document(
  title: book.title,
  author: book.authors,
  date: datetime(year: book.date.at(0), month: book.date.at(1), day: book.date.at(2)),
)

// --- Text --------------------------------------------------------------------
#set text(font: "Libertinus Serif", size: 12pt, lang: book.language, fill: black)
#set par(justify: true, leading: 0.78em, spacing: 0.78em, first-line-indent: 1.3em)
#show link: it => underline(stroke: 0.4pt + luma(45%), offset: 2pt, evade: true, it)
#set list(indent: 0.4em, body-indent: 0.7em, spacing: 0.8em, marker: [–])
#set enum(indent: 0.4em, body-indent: 0.7em, spacing: 0.8em)
#show list: set block(above: 1.3em, below: 1.3em)
#show enum: set block(above: 1.3em, below: 1.3em)
#show list: set par(justify: false)
#show enum: set par(justify: false)
#set footnote.entry(separator: line(length: 18%, stroke: rule), gap: 0.7em)
#show footnote.entry: set text(size: 9.5pt)
#show footnote.entry: set par(leading: 0.6em, justify: false)

#show quote.where(block: true): it => block(
  above: 1.5em, below: 1.5em, inset: (left: 1.1em), stroke: (left: 1.2pt + luma(45%)),
  { set par(first-line-indent: 0pt); emph(it.body) },
)

#set raw(theme: none)
#show raw: set text(size: 9.5pt)
#show raw.where(block: true): it => block(
  width: 100%, above: 1.4em, below: 1.4em, inset: 0.9em, stroke: rule, radius: 2pt,
  { set par(justify: false, leading: 0.6em, first-line-indent: 0pt); it },
)

// --- Figures and tables ------------------------------------------------------
// Captions are the source's own: no "Figure 3" the author never wrote.
#set figure(numbering: none, supplement: none)
#show figure: set block(above: 1.6em, below: 1.6em)
#show figure.where(kind: table): set block(breakable: true)
#show figure.caption: it => {
  set text(size: 9.5pt, fill: soft, style: "italic")
  set par(justify: false, leading: 0.6em)
  it.body
}
// At its own size, up to the text's width and most of a page's height.
#let picture(path, alt) = context {
  let natural = measure(image(path))
  let scale = calc.min(1, 123mm / natural.width, 145mm / natural.height)
  box(image(path, alt: alt, width: natural.width * scale))
}
#set table(inset: 6pt, stroke: 0.4pt + luma(55%))
#show table: set text(size: 9.5pt)
#show table: set par(justify: false, leading: 0.55em, first-line-indent: 0pt)

// The break inside a chapter. Pandoc names it one way or the other by version.
#let horizontalrule = block(
  width: 100%, above: 2em, below: 2em, align(center, line(length: 14%, stroke: 0.8pt + black)),
)
#let divider() = horizontalrule

// --- Headings ----------------------------------------------------------------
#let opening(body) = {
  v(20mm)
  set par(justify: false, leading: 0.4em, first-line-indent: 0pt)
  set text(font: title-font, size: 25pt, weight: "regular", hyphenate: false)
  block(below: 1.1em, body)
}
#show heading: set par(justify: false, leading: 0.45em, first-line-indent: 0pt)
#show heading: set text(hyphenate: false)
#show heading.where(level: 1): it => {
  pagebreak(weak: true)
  opening(it.body)
}
#show heading.where(level: 2): set text(font: title-font, size: 17pt, weight: "regular")
#show heading.where(level: 2): set block(above: 2em, below: 1em, sticky: true)
#show heading.where(level: 3): set text(size: 13pt, weight: "semibold")
#show heading.where(level: 3): set block(above: 1.7em, below: 0.9em, sticky: true)
#show heading.where(level: 4): set text(size: 12pt, weight: "regular", style: "italic")
#show heading.where(level: 4): set block(above: 1.5em, below: 0.8em, sticky: true)

// Where a chapter comes from, between its title and its text.
#let attribution(body) = block(above: 0pt, below: 2.2em, width: 100%, {
  set text(size: 9.5pt, fill: soft)
  set par(justify: false, leading: 0.6em, first-line-indent: 0pt)
  body
  v(0.9em, weak: true)
  line(length: 100%, stroke: rule)
})

// --- Pages -------------------------------------------------------------------
// One line, however long the title: the rest is clipped, never wrapped.
#let running(body) = block(width: 100%, height: 13pt, clip: true, align(center, {
  set text(size: 9pt, fill: soft, style: "italic", hyphenate: false, top-edge: "ascender", bottom-edge: "descender")
  set par(justify: false, first-line-indent: 0pt)
  body
}))

#set page(
  // 3:4, the ratio of the reMarkable and Kindle Scribe screens, at their size.
  width: 157mm,
  height: 209.3mm,
  margin: (x: 17mm, top: 21mm, bottom: 19mm),
  header-ascent: 35%,
  header: context {
    let page = here().page()
    let chapters = query(heading.where(level: 1))
    // A page that opens a chapter carries its title already.
    if chapters.any(h => h.location().page() == page) { return }
    let current = chapters.filter(h => h.location().page() < page)
    if calc.even(page) or current.len() == 0 { running(book.title) } else { running(current.last().body) }
  },
  footer: context align(center, text(size: 9pt, fill: soft, counter(page).display("1"))),
)

// --- Cover and contents ------------------------------------------------------
#if book.cover != none {
  page(
    margin: 0pt, header: none, footer: none, fill: rgb(book.ground),
    align(center + horizon, image(book.cover, height: 100%, alt: book.title)),
  )
} else {
  page(header: none, footer: none, align(center + horizon, {
    set par(justify: false, leading: 0.5em, first-line-indent: 0pt)
    block(below: 1.4em, text(font: title-font, size: 30pt, hyphenate: false, book.title))
    if book.subtitle != none { block(below: 1.4em, text(size: 14pt, book.subtitle)) }
    text(size: 12pt, fill: soft, book.authors.join([ · ]))
  }))
}

#{
  opening(book.toc)
  v(5mm)
  show link: it => it.body // no underlines: the whole page is links
  set par(justify: false, leading: 0.5em, first-line-indent: 0pt)
  set outline.entry(fill: box(width: 1fr, inset: (left: 0.4em, right: 0.2em), repeat(text(fill: luma(45%))[.], gap: 0.35em)))
  show outline.entry.where(level: 1): it => { v(1.1em, weak: true); strong(it) }
  show outline.entry.where(level: 2): set text(size: 10.5pt)
  show outline.entry.where(level: 2): set block(above: 0.8em)
  outline(title: none, depth: 2, indent: 1.2em)
}

