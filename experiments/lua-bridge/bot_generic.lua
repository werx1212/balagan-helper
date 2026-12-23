-- Мост между Dota и brain.py: отправляет состояние бота, выполняет ответную команду.
-- Решений здесь нет, все они принимаются в Python.

local BRAIN_URL = ":8080/act"
local SEND_INTERVAL = 0.2
local REQUEST_TIMEOUT = 2
local SCAN_RADIUS = 1600
local LAST_ABILITY_SLOT = 23
local LAST_ITEM_SLOT = 16

local nextSendTime = -math.huge
local pendingSince = nil
local requestId = 0

local function encode(value)
	local kind = type(value)
	if kind == "number" then
		return string.format("%.2f", value)
	elseif kind == "boolean" then
		return tostring(value)
	elseif kind == "string" then
		return '"' .. value:gsub('[%c"\\]', "_") .. '"'
	end
	local parts = {}
	if value.isList then
		for _, item in ipairs(value) do
			parts[#parts + 1] = encode(item)
		end
		return "[" .. table.concat(parts, ",") .. "]"
	end
	for key, item in pairs(value) do
		parts[#parts + 1] = '"' .. key .. '":' .. encode(item)
	end
	return "{" .. table.concat(parts, ",") .. "}"
end

local function describeUnit(bot, unit)
	local position = unit:GetLocation()
	return {
		name = unit:GetUnitName(),
		x = position.x,
		y = position.y,
		hp = unit:GetHealth(),
		max_hp = unit:GetMaxHealth(),
		distance = GetUnitToUnitDistance(bot, unit),
	}
end

local function nearbyUnits(bot, listType)
	local units, described = {}, { isList = true }
	for _, unit in pairs(GetUnitList(listType)) do
		if unit ~= bot and unit:IsAlive() and GetUnitToUnitDistance(bot, unit) <= SCAN_RADIUS then
			units[#units + 1] = unit
			described[#described + 1] = describeUnit(bot, unit)
		end
	end
	return units, described
end

local function describeAbility(ability, slot)
	return {
		slot = slot,
		name = ability:GetName(),
		ready = ability:IsFullyCastable(),
		behavior = ability:GetBehavior(),
		target_team = ability:GetTargetTeam(),
		range = ability:GetCastRange(),
	}
end

local function collectState(bot)
	local enemies, enemyData = nearbyUnits(bot, UNIT_LIST_ENEMIES)
	local allies, allyData = nearbyUnits(bot, UNIT_LIST_ALLIED_HEROES)

	local abilities, items = { isList = true }, { isList = true }
	for slot = 0, LAST_ABILITY_SLOT do
		local ability = bot:GetAbilityInSlot(slot)
		if ability then
			local data = describeAbility(ability, slot)
			data.can_level = ability:CanAbilityBeUpgraded()
			abilities[#abilities + 1] = data
		end
	end
	for slot = 0, LAST_ITEM_SLOT do
		local item = bot:GetItemInSlot(slot)
		if item then
			items[#items + 1] = describeAbility(item, slot)
		end
	end

	local state = describeUnit(bot, bot)
	state.player = bot:GetPlayerID()
	state.time = GameTime()
	state.alive = bot:IsAlive()
	state.busy = bot:IsUsingAbility() or bot:IsChanneling()
	state.gold = bot:GetGold()
	state.points = bot:GetAbilityPoints()
	state.enemies = enemyData
	state.allies = allyData
	state.abilities = abilities
	state.items = items
	return state, { enemy = enemies, ally = allies }
end

-- Команды: по одной на строку, поля через пробел. Индексы юнитов начинаются с 1.
local function execute(bot, line, units)
	local words = {}
	for word in line:gmatch("%S+") do
		words[#words + 1] = word
	end
	local command = words[1]

	if command == "level" then
		bot:ActionImmediate_LevelAbility(words[2])
	elseif command == "buy" then
		local result = bot:ActionImmediate_PurchaseItem(words[2])
		print("[MIDWAY] покупка " .. words[2] .. ": код " .. tostring(result))
	elseif command == "move" then
		bot:Action_MoveToLocation(Vector(tonumber(words[2]), tonumber(words[3]), 0))
	elseif command == "attack" then
		local unit = units.enemy[tonumber(words[2])]
		if unit and not unit:IsNull() and unit:IsAlive() then
			bot:Action_AttackUnit(unit, false)
		end
	elseif command == "cast" then
		-- cast ability|item слот none|self|enemy|ally|point [индекс | x y]
		local slot = tonumber(words[3])
		local ability = words[2] == "item" and bot:GetItemInSlot(slot) or bot:GetAbilityInSlot(slot)
		if not ability or not ability:IsFullyCastable() then
			return
		end
		local target = words[4]
		if target == "none" then
			bot:Action_UseAbility(ability)
		elseif target == "self" then
			bot:Action_UseAbilityOnEntity(ability, bot)
		elseif target == "point" then
			bot:Action_UseAbilityOnLocation(ability, Vector(tonumber(words[5]), tonumber(words[6]), 0))
		else
			local unit = units[target][tonumber(words[5])]
			if unit and not unit:IsNull() and unit:IsAlive() then
				bot:Action_UseAbilityOnEntity(ability, unit)
			end
		end
	end
end

function Think()
	local now = GameTime()
	if pendingSince and now - pendingSince < REQUEST_TIMEOUT then
		return
	end
	if now < nextSendTime then
		return
	end
	nextSendTime = now + SEND_INTERVAL
	pendingSince = now
	requestId = requestId + 1

	local bot = GetBot()
	local currentId = requestId
	local state, units = collectState(bot)
	local request = CreateHTTPRequest(BRAIN_URL)
	request:SetHTTPRequestRawPostBody("application/json", encode(state))
	request:Send(function(result)
		if currentId ~= requestId then
			return -- ответ опоздал, уже отправлен новый запрос
		end
		pendingSince = nil
		if result.StatusCode ~= 200 then
			print("[MIDWAY] brain.py не ответил, код " .. tostring(result.StatusCode))
			return
		end
		for line in result.Body:gmatch("[^\n]+") do
			execute(bot, line, units)
		end
	end)
end
