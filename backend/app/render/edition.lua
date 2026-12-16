-- What Pandoc's Typst writer needs to know about a Thothly book: the classes it
-- would drop, and the references it would turn into compile errors.

local book_language = "en"

local function usable(lang)
  return lang and lang:match("^%l%l%l?$") and lang
end

-- Identifiers become Typst labels: useless here, and fatal when one is doubled.
local function unnamed(el)
  el.identifier = ""
  return el
end

local function quoted(text)
  return '"' .. text:gsub("\\", "\\\\"):gsub('"', '\\"'):gsub("%c", " ") .. '"'
end

local function file_exists(path)
  if path:match("^%a[%w+.-]*:") then return false end
  local file = io.open(path, "rb")
  if file then file:close() end
  return file ~= nil
end

return {
  { Meta = function(meta)
      if meta["book-language"] then
        book_language = usable(pandoc.utils.stringify(meta["book-language"])) or book_language
      end
    end },
  {
    -- Hyphenation and quotes follow each chapter's own language.
    Header = function(el)
      local lang = usable(el.attributes.lang) or book_language
      unnamed(el)
      if el.level > 1 then return el end
      return { pandoc.RawBlock("typst", '#set text(lang: "' .. lang .. '")'), el }
    end,
    Div = function(el)
      unnamed(el)
      if not el.classes:includes("source-attribution") then return el.content end
      el = el:walk({ Str = function(str)
        if str.text == "|" then return pandoc.Str("·") end
      end })
      local out = pandoc.List({ pandoc.RawBlock("typst", "#attribution[") })
      out:extend(el.content)
      out:insert(pandoc.RawBlock("typst", "]"))
      return out
    end,
    Span = function(el) return el.content end,
    Code = unnamed,
    CodeBlock = unnamed,
    Table = unnamed,
    -- A figure whose image couldn't be had takes its caption along.
    Figure = function(el)
      local empty = el.content:find_if(function(block)
        return not (block.content and #block.content == 0)
      end) == nil
      return empty and {} or unnamed(el)
    end,
    -- A link that leads nowhere from a file (a fragment, a relative path).
    Link = function(el)
      unnamed(el)
      if el.target:match("^https?://.") or el.target:match("^mailto:.") then return el end
      return el.content
    end,
    -- Sized by the template: each Pandoc version writes images its own way, and
    -- none keeps a wide one inside the margins.
    Image = function(el)
      if not file_exists(el.src) then return {} end
      return pandoc.RawInline("typst", "#picture(" .. quoted(el.src) .. ", "
        .. quoted(pandoc.utils.stringify(el.caption)) .. ")")
    end,
  },
}
