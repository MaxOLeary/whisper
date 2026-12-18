local HOME = os.getenv("HOME") or ""

local function read_positive_pid(path)
    local handle = io.open(path, "r")
    if handle == nil then
        return nil
    end
    local text = handle:read("*a") or ""
    handle:close()
    local digits = string.match(text, "^%s*(%d+)%s*$")
    if digits == nil then
        return nil
    end
    local pid = tonumber(digits)
    if pid == nil or pid <= 0 then
        return nil
    end
    return pid
end

local function proc_directory_opens(pid)
    local handle = io.open("/proc/" .. tostring(pid), "r")
    if handle == nil then
        return false
    end
    handle:close()
    return true
end

local function child_path(runtime, name)
    if string.sub(runtime, -1) == "/" then
        return runtime .. name
    end
    return runtime .. "/" .. name
end

function whisper_take_alive(runtime)
    if type(runtime) ~= "string" or runtime == "" then
        return false
    end
    local names = { "recording.pid", "take.pid" }
    for _, name in ipairs(names) do
        local pid = read_positive_pid(child_path(runtime, name))
        if pid ~= nil and proc_directory_opens(pid) then
            return true
        end
    end
    return false
end

function whisper_escape_decision(runtime)
    if runtime == nil or runtime == "" then
        runtime = HOME .. "/.config/whisper/linux"
    end
    if whisper_take_alive(runtime) then
        return {
            ok = true,
            command = "/home/josepholeary/.local/bin/whisper cancel",
        }
    end
    return { ok = false }
end
