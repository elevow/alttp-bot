-- alttp-bot bridge: runs inside BizHawk and lets the Python bot drive it.
--
-- BizHawk connects out to the bot (start it with `alttp-bot launch`). The bot then
-- sends requests and this script answers each one; the emulator only advances a
-- frame when a request says so. The protocol is described in docs/bridge-protocol.md.

local PROTOCOL_VERSION = 4

-- How long one wait for a request may block BizHawk's window, in milliseconds.
local RECEIVE_TIMEOUT_MS = 50
-- After this many empty waits in a row, pause emulation and let the window breathe.
local IDLE_WAITS_BEFORE_PAUSE = 10
-- While idle, check this often (in waits) that the bot is still there.
local IDLE_WAITS_PER_PROBE = 20
local RECONNECT_INTERVAL_S = 1
-- A failed connection attempt freezes the window for about two seconds, so only
-- try this often when there is no sign that a bot is listening.
local BLIND_RECONNECT_INTERVAL_S = 15
local MAX_ADVANCE_FRAMES = 100000

local BUTTONS = {}
for _, name in ipairs({ "Up", "Down", "Left", "Right", "Select", "Start", "Y", "B", "X", "A", "L", "R" }) do
    BUTTONS[name] = true
end

-- Hex-encode a binary string. Formatting many bytes per call is several times
-- faster than building the result one byte at a time.
local HEX_CHUNK = 200
local HEX_FORMAT = string.rep("%02x", HEX_CHUNK)

local function to_hex(data)
    local out = {}
    local length = #data
    local at = 1
    while at + HEX_CHUNK - 1 <= length do
        out[#out + 1] = string.format(HEX_FORMAT, string.byte(data, at, at + HEX_CHUNK - 1))
        at = at + HEX_CHUNK
    end
    if at <= length then
        out[#out + 1] = string.format(string.rep("%02x", length - at + 1), string.byte(data, at, length))
    end
    return table.concat(out)
end

-- True while emulation is paused because this script paused it, not the user.
local paused_by_bridge = false

local function pause()
    if not client.ispaused() then
        client.pause()
        paused_by_bridge = true
    end
end

local function resume()
    if paused_by_bridge then
        client.unpause()
        paused_by_bridge = false
    end
end

local function split(text, separator)
    local parts = {}
    local start = 1
    while true do
        local at = string.find(text, separator, start, true)
        if not at then
            parts[#parts + 1] = string.sub(text, start)
            return parts
        end
        parts[#parts + 1] = string.sub(text, start, at - 1)
        start = at + 1
    end
end

local function integer(text, what, low, high)
    local value = math.tointeger(tonumber(text))
    if not value then
        error(what .. " must be a whole number, got '" .. tostring(text) .. "'", 0)
    end
    if (low and value < low) or (high and value > high) then
        error(what .. " out of range: " .. value, 0)
    end
    return value
end

local function required(text, what)
    if not text or text == "" then
        error("missing " .. what, 0)
    end
    return text
end

-- Colours travel as AARRGGBB hex; an empty value means "none".
local function colour(text)
    if not text or text == "" then
        return nil
    end
    local value = tonumber(text, 16)
    if not value then
        error("bad colour '" .. text .. "'", 0)
    end
    return value
end

local function domain_size(name)
    for _, known in pairs(memory.getmemorydomainlist()) do
        if known == name then
            return memory.getmemorydomainsize(name)
        end
    end
    error("unknown memory domain '" .. tostring(name) .. "'", 0)
end

-- The core BizHawk is configured to use for SNES games (e.g. "BSNESv115+").
local function snes_core()
    local ok, core = pcall(function()
        return client.getconfig().PreferredCores["SNES"]
    end)
    return ok and tostring(core) or "unknown"
end

local function info_fields()
    return table.concat({
        "system=" .. emu.getsystemid(),
        "core=" .. snes_core(),
        "rom_name=" .. gameinfo.getromname(),
        "rom_hash=" .. gameinfo.getromhash(),
        "bizhawk=" .. client.getversion(),
    }, "\t")
end

local commands = {}

function commands.ping()
    return ""
end

function commands.info()
    return info_fields()
end

function commands.framecount()
    return tostring(emu.framecount())
end

function commands.domains()
    local out = {}
    for _, name in pairs(memory.getmemorydomainlist()) do
        out[#out + 1] = name .. "=" .. memory.getmemorydomainsize(name)
    end
    table.sort(out)
    return table.concat(out, "\t")
end

-- read <domain> <address> <length>
function commands.read(args)
    local size = domain_size(args[1])
    local address = integer(args[2], "address", 0, size - 1)
    local length = integer(args[3], "length", 1, size - address)
    return to_hex(memory.read_bytes_as_binary_string(address, length, args[1]))
end

-- write <domain> <address> <hex bytes>: change memory. For setting up tests only.
function commands.write(args)
    local size = domain_size(args[1])
    local address = integer(args[2], "address", 0, size - 1)
    local hex = required(args[3], "bytes")
    if #hex % 2 ~= 0 or string.find(hex, "%X") then
        error("bytes must be pairs of hex digits", 0)
    end
    if address + #hex / 2 > size then
        error("write runs past the end of " .. args[1], 0)
    end
    for at = 1, #hex, 2 do
        memory.writebyte(address + (at - 1) // 2, tonumber(string.sub(hex, at, at + 1), 16), args[1])
    end
    return ""
end

-- advance <frames> [<button>,<button>...]: run frames with those buttons held.
function commands.advance(args)
    local frames = integer(args[1], "frame count", 0, MAX_ADVANCE_FRAMES)
    local held = {}
    if args[2] and args[2] ~= "" then
        for _, name in ipairs(split(args[2], ",")) do
            if not BUTTONS[name] then
                error("unknown button '" .. name .. "'", 0)
            end
            held[name] = true
        end
    end
    resume()
    for _ = 1, frames do
        joypad.set(held, 1)
        emu.frameadvance()
    end
    return tostring(emu.framecount())
end

function commands.save_slot(args)
    savestate.saveslot(integer(args[1], "slot", 1, 10), true)
    return ""
end

function commands.load_slot(args)
    local slot = integer(args[1], "slot", 1, 10)
    if not savestate.loadslot(slot, true) then
        error("could not load savestate slot " .. slot, 0)
    end
    return tostring(emu.framecount())
end

function commands.save_file(args)
    savestate.save(required(args[1], "path"), true)
    return ""
end

function commands.load_file(args)
    local path = required(args[1], "path")
    if not savestate.load(path, true) then
        error("could not load savestate " .. path, 0)
    end
    return tostring(emu.framecount())
end

-- screenshot <path> [overlay]: with "overlay", the picture includes the drawings.
function commands.screenshot(args)
    local path = required(args[1], "path")
    client.setscreenshotosd(args[2] == "overlay")
    client.screenshot(path)
    return ""
end

-- Power-cycle the console.
function commands.reset()
    client.reboot_core()
    return tostring(emu.framecount())
end

-- open_rom <path>: load another ROM in place of this one, from power-on.
function commands.open_rom(args)
    client.openrom(required(args[1], "path"))
    return info_fields()
end

-- speed <percent>: 100 is real time; higher runs faster.
function commands.speed(args)
    client.speedmode(integer(args[1], "speed", 1, 6400))
    return ""
end

-- Overlay drawing, in game-screen pixels. Drawings stay until draw_clear.
function commands.draw_clear()
    gui.clearGraphics()
    return ""
end

-- draw_text <x> <y> <colour> <background> <text>
function commands.draw_text(args)
    gui.pixelText(
        integer(args[1], "x"),
        integer(args[2], "y"),
        args[5] or "",
        colour(args[3]) or 0xFFFFFFFF,
        colour(args[4]) or 0x00000000
    )
    return ""
end

-- draw_line <x1> <y1> <x2> <y2> <colour>
function commands.draw_line(args)
    gui.drawLine(
        integer(args[1], "x1"),
        integer(args[2], "y1"),
        integer(args[3], "x2"),
        integer(args[4], "y2"),
        colour(args[5]) or 0xFFFFFFFF
    )
    return ""
end

-- draw_box <x1> <y1> <x2> <y2> <line colour> <fill colour>
function commands.draw_box(args)
    gui.drawBox(
        integer(args[1], "x1"),
        integer(args[2], "y1"),
        integer(args[3], "x2"),
        integer(args[4], "y2"),
        colour(args[5]) or 0xFFFFFFFF,
        colour(args[6])
    )
    return ""
end

-- The bot is leaving on purpose; go back to waiting for the next one.
function commands.bye()
    return ""
end

local function clean(text)
    return (string.gsub(tostring(text), "[\r\n\t]", " "))
end

-- Run every command in a request, stopping at the first failure.
-- Returns the response and whether the bot said goodbye.
local function serve(request)
    local results = {}
    local goodbye = false
    for _, line in ipairs(split(request, "\n")) do
        local args = split(line, "\t")
        local name = table.remove(args, 1)
        local handler = commands[name]
        if not handler then
            results[#results + 1] = "err\tunknown command '" .. clean(name) .. "'"
            break
        end
        local ok, result = pcall(handler, args)
        if not ok then
            results[#results + 1] = "err\t" .. clean(result)
            break
        end
        results[#results + 1] = "ok\t" .. result
        if name == "bye" then
            goodbye = true
            break
        end
    end
    return table.concat(results, "\n"), goodbye
end

local function send(text)
    local ok, sent = pcall(comm.socketServerSend, text)
    return ok and sent ~= nil and sent > 0
end

local function greet()
    comm.socketServerSetTimeout(RECEIVE_TIMEOUT_MS)
    return send("hello alttp-bot-bridge " .. PROTOCOL_VERSION .. "\t" .. info_fields())
end

-- The bot leaves this file in place while it is listening for BizHawk.
local function listening_marker()
    local dir = os.getenv("TEMP") or os.getenv("TMP")
    local ok, port = pcall(comm.socketServerGetPort)
    if not dir or not ok or not port then
        return nil
    end
    return dir .. "\\alttp-bot-" .. tostring(port) .. ".listening"
end

local function bot_is_listening(marker)
    local file = marker and io.open(marker, "r")
    if file then
        file:close()
        return true
    end
    return false
end

local function reconnect()
    -- Setting the address makes BizHawk open a fresh connection.
    local ok = pcall(comm.socketServerSetIp, comm.socketServerGetIp())
    return ok and greet()
end

-- Pause and keep BizHawk usable until a bot connects again.
local function wait_for_bot()
    pause()
    print("alttp-bot bridge: no bot connected; paused and waiting")
    local marker = listening_marker()
    local last_attempt = os.time()
    while true do
        emu.yield()
        local since = os.time() - last_attempt
        local due = since >= BLIND_RECONNECT_INTERVAL_S
            or (since >= RECONNECT_INTERVAL_S and bot_is_listening(marker))
        if due then
            last_attempt = os.time()
            if reconnect() then
                print("alttp-bot bridge: bot connected")
                return
            end
        end
    end
end

local has_socket, connected = pcall(comm.socketServerIsConnected)
if not has_socket or not connected then
    print("alttp-bot bridge: no socket connection. Start BizHawk with `alttp-bot launch`.")
    return
end

-- BizHawk's own on-screen messages ("screenshot saved", speed changes) would
-- cover the bot's overlay and end up in captured pictures.
client.displaymessages(false)

if greet() then
    print("alttp-bot bridge: bot connected")
else
    wait_for_bot()
end

local idle_waits = 0
while true do
    local ok, request = pcall(comm.socketServerResponse)
    if ok and request ~= nil and request ~= "" then
        idle_waits = 0
        local response, goodbye = serve(request)
        if not send(response) or goodbye then
            wait_for_bot()
        end
    else
        -- Nothing arrived: either the bot is thinking, or it has gone away.
        idle_waits = idle_waits + 1
        local lost = not ok
        if not lost and idle_waits % IDLE_WAITS_PER_PROBE == 0 then
            lost = not send("")
        end
        if lost then
            idle_waits = 0
            wait_for_bot()
        elseif idle_waits >= IDLE_WAITS_BEFORE_PAUSE then
            pause()
            emu.yield()
        end
    end
end
