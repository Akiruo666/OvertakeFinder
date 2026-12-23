-- Replay Dump: writes what CSP reads from the replay that plays (new format, v2), as reference data for
-- the v2 reader of AC Overtake Finder (docs/v2-format.md in that repository).
--
-- Two files next to the replays (Documents\Assetto Corsa\replay):
--   replaydump_<replay>.csv   time, car, position, velocity, look, up, inputs: every `step` seconds over
--                             the chosen stretches, for the chosen cars (ac.ReplayFile():sample())
--   replaydump_<replay>.txt   info, the laps of every car and every event (ac.ReplayFile():laps(), :events())
-- Times are seconds since the start of the replay, as ac.ReplayFile() gives them.

local settings = {
  cars = '0, 2, 3',        -- 0-based car indexes
  starts = '792.6, 1192.6', -- start of each stretch (s); the defaults are two chunk starts of the test replay
  length = 40,             -- seconds per stretch
  step = 0.03,             -- seconds between samples
}

local job = nil            -- running dump: {file, rows, queue, pos, name}
local message = 'Start a replay of the new format, then press "Write reference data".'

local function numbers(text)
  local out = {}
  for v in tostring(text):gmatch('[%d%.]+') do out[#out + 1] = tonumber(v) end
  return out
end

local function v3(v)
  if v == nil then return ',,' end
  return string.format('%.4f,%.4f,%.4f', v.x, v.y, v.z)
end

local function value(v)
  local t = type(v)
  if t == 'number' then return string.format('%.6g', v) end
  if t == 'boolean' or t == 'string' then return tostring(v) end
  if t == 'userdata' or t == 'cdata' or t == 'table' then
    local ok, isVec = pcall(function () return v.x ~= nil and v.y ~= nil and v.z ~= nil end)
    if ok and isVec then return string.format('(%.4f %.4f %.4f)', v.x, v.y, v.z) end
    if t == 'table' then
      local parts = {}
      for k, x in pairs(v) do parts[#parts + 1] = tostring(k)..'='..value(x) end
      table.sort(parts)
      return '{'..table.concat(parts, ' ')..'}'
    end
  end
  return tostring(v)
end

local function replayName()
  local ok, name = pcall(ac.getReplayFilename)
  name = ok and name or nil
  if not name or name == '' then return 'current' end
  return (name:match('([^/\\]+)$') or name):gsub('%.acreplay$', '')
end

local function start()
  if not ac.ReplayFile then
    message = 'This CSP has no ac.ReplayFile() (needs CSP 0.3.2 or newer).'
    return
  end
  local ok, file, err = pcall(ac.ReplayFile)
  if not ok or not file then
    message = 'Can’t open the replay: '..tostring(ok and err or file)..' (is a replay of the new format playing?)'
    return
  end
  local info = file:info()
  local cars, starts = numbers(settings.cars), numbers(settings.starts)
  local queue = {}
  for _, s in ipairs(starts) do
    local t = s
    while t <= s + settings.length + 1e-6 do
      for _, c in ipairs(cars) do queue[#queue + 1] = {t, c} end
      t = t + settings.step
    end
  end
  job = {file = file, info = info, queue = queue, pos = 1, name = replayName(),
    rows = {'time,car,px,py,pz,vx,vy,vz,lx,ly,lz,ux,uy,uz,gas,brake,clutch,handbrake,steer,rpm,gear,connected'}}
  message = string.format('Reading %d samples…', #queue)
end

local function writeSummary(j)
  local lines = {}
  local info = j.info
  lines[#lines + 1] = string.format('replay %s duration %.3f interval %s live %s track %s layout %s',
    j.name, info.duration or -1, tostring(info.interval), tostring(info.live), tostring(info.track), tostring(info.trackLayout))
  for i, c in ipairs(info.cars or {}) do
    lines[#lines + 1] = string.format('car %d model=%s skin=%s driver=%s nation=%s team=%s', i - 1,
      tostring(c.model), tostring(c.skin), tostring(c.driver), tostring(c.nation), tostring(c.team))
  end
  for i = 0, #(info.cars or {}) - 1 do
    local ok, laps = pcall(j.file.laps, j.file, i)
    if ok and laps then
      for _, l in ipairs(laps) do lines[#lines + 1] = 'lap car='..i..' '..value(l) end
    end
  end
  local ok, events = pcall(j.file.events, j.file)
  if ok and events then
    for _, e in ipairs(events) do lines[#lines + 1] = 'event '..value(e) end
  else
    lines[#lines + 1] = 'events: '..tostring(events)
  end
  return table.concat(lines, '\n')
end

local function step()
  local j = job
  local done = 0
  while j.pos <= #j.queue and done < 400 do
    local t, c = j.queue[j.pos][1], j.queue[j.pos][2]
    local ok, p = pcall(j.file.sample, j.file, c, t)
    if ok and p then
      j.rows[#j.rows + 1] = string.format('%.4f,%d,%s,%s,%s,%s,%.4f,%.4f,%.4f,%.4f,%.3f,%.1f,%d,%s', t, c,
        v3(p.position), v3(p.velocity), v3(p.look), v3(p.up), p.gas or 0, p.brake or 0, p.clutch or 0, p.handbrake or 0,
        p.steer or 0, p.rpm or 0, p.gear or 0, tostring(p.connected))
    else
      j.rows[#j.rows + 1] = string.format('%.4f,%d,,,,,,,,,,,,,,,,,,,,nil', t, c)
    end
    j.pos, done = j.pos + 1, done + 1
  end
  message = string.format('Reading samples: %d %%', math.floor(100 * (j.pos - 1) / math.max(1, #j.queue)))
  if j.pos > #j.queue then
    local folder = ac.getFolder(ac.FolderID.Replays)
    local csv = folder..'/replaydump_'..j.name..'.csv'
    local txt = folder..'/replaydump_'..j.name..'.txt'
    local ok1 = io.save(csv, table.concat(j.rows, '\n'))
    local ok2 = io.save(txt, writeSummary(j))
    pcall(j.file.close, j.file)
    job = nil
    message = (ok1 and ok2) and ('Written:\n'..csv..'\n'..txt) or 'Writing failed (no I/O access for this app?)'
  end
end

function windowMain(dt)
  if job then
    local ok, err = pcall(step)
    if not ok then job = nil; message = 'Stopped: '..tostring(err) end
  end
  ui.text('Cars (0-based):')
  ui.sameLine(150)
  ui.setNextItemWidth(330)
  settings.cars = ui.inputText('##cars', settings.cars)
  ui.text('Stretch starts (s):')
  ui.sameLine(150)
  ui.setNextItemWidth(330)
  settings.starts = ui.inputText('##starts', settings.starts)
  ui.setNextItemWidth(470)
  settings.length = ui.slider('##length', settings.length, 5, 120, 'Length of each stretch: %.0f s')
  ui.setNextItemWidth(470)
  settings.step = ui.slider('##step', settings.step, 0.015, 0.5, 'Step: %.3f s')
  ui.offsetCursorY(6)
  if job then ui.pushDisabled() end
  if ui.button('Write reference data', vec2(220, 0)) and not job then start() end
  if job then ui.popDisabled() end
  ui.offsetCursorY(6)
  ui.textWrapped(message)
end
