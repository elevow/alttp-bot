-- alttp-bot bridge: runs inside BizHawk and connects it to the Python bot.
--
-- For now this only announces itself over the socket so the launcher can confirm
-- that BizHawk, the ROM, and the socket connection all work. The command protocol
-- (memory reads, input, frame advance, savestates) is added on top of this.

local PROTOCOL_VERSION = 0

-- The core BizHawk is configured to use for SNES games (e.g. "BSNESv115+").
local function snes_core()
    local ok, core = pcall(function()
        return client.getconfig().PreferredCores["SNES"]
    end)
    return ok and tostring(core) or "unknown"
end

local function hello()
    local fields = {
        "system=" .. emu.getsystemid(),
        "core=" .. snes_core(),
        "rom_name=" .. gameinfo.getromname(),
        "rom_hash=" .. gameinfo.getromhash(),
        "bizhawk=" .. client.getversion(),
    }
    return "hello alttp-bot-bridge " .. PROTOCOL_VERSION .. "\t" .. table.concat(fields, "\t")
end

if not comm.socketServerIsConnected() then
    print("alttp-bot bridge: no socket connection. Start BizHawk with `alttp-bot launch`.")
    return
end

comm.socketServerSend(hello())
print("alttp-bot bridge: connected")

while true do
    emu.frameadvance()
end
