-- Motorcycle profile: the stock car profile with a motorcycle's access tags, size and limits.
--
-- Written for delivery motorcycles, which are small and mostly 125 cc or less. Many countries keep those off
-- motorways and motorroads (South Korea all motorcycles, Japan and much of Europe the small ones), so this
-- profile does too unless a way allows motorcycles explicitly.
--
-- In town a delivery motorcycle does not go much faster on a main road than down a side street: the main road
-- has a traffic light every few hundred metres and the traffic around it, the side street neither. The car
-- profile's speeds (65 km/h on a primary road, 25 on a residential one) send it round by the main roads, so
-- this profile narrows that gap, caps main roads below their speed limit and costs each traffic light more.
--
-- The build copies this file next to the stock profiles, so `require('car')` loads the car profile of the
-- pinned OSRM version, and only what differs is set here.

local car = require('car')

local ALLOWED = Set {'yes', 'designated', 'permissive'}

-- km/h by highway class: the default where a way has no limit, and the most a way of that class gets.
local SPEEDS = {
  trunk = 45,
  trunk_link = 30,
  primary = 40,
  primary_link = 25,
  secondary = 35,
  secondary_link = 25,
  tertiary = 32,
  tertiary_link = 22,
  unclassified = 28,
  residential = 28,
  living_street = 18,
  service = 20,
}

function setup()
  local profile = car.setup()

  profile.access_tags_hierarchy = Sequence {'motorcycle', 'motor_vehicle', 'vehicle', 'access'}
  -- Turn restrictions that name a vehicle (restriction:motorcycle, except=motorcycle).
  profile.restrictions = Sequence {'motorcycle', 'motor_vehicle', 'vehicle'}
  profile.access_tag_whitelist['motorcycle'] = true
  profile.access_tag_whitelist['motorcar'] = nil

  -- A scooter fits through what stops a car: narrow lanes, low clearances, light weight limits.
  profile.vehicle_height = 1.5
  profile.vehicle_width = 0.9
  profile.vehicle_length = 2.2
  profile.vehicle_weight = 300

  -- A delivery motorcycle rarely holds more than this, whatever the limit.
  profile.vehicle_max_speed = 80

  for highway, speed in pairs(SPEEDS) do
    profile.speeds.highway[highway] = speed
  end
  -- Seconds of waiting at a traffic light, on average (the car profile's is 2).
  profile.properties.traffic_signal_penalty = 15
  -- An alley is a way through for a motorcycle, not a last resort (the car profile halves its rate).
  profile.service_penalties.alley = nil

  -- Turning and turning back cost a motorcycle less time than a car.
  profile.properties.u_turn_penalty = 10
  profile.turn_penalty = 5

  return profile
end

local function motorcycle_tag_allows(way)
  return ALLOWED[way:get_value_by_key('motorcycle')] or ALLOWED[way:get_value_by_key('motor_vehicle')]
end

local function capped(speed, rate, limit)
  if speed <= limit then
    return speed, rate
  end
  if rate > 0 then
    rate = rate * limit / speed
  end
  return limit, rate
end

function process_way(profile, way, result, relations)
  local highway = way:get_value_by_key('highway')
  local motorroad = way:get_value_by_key('motorroad')
  if (highway == 'motorway' or highway == 'motorway_link' or motorroad == 'yes') and not motorcycle_tag_allows(way) then
    return
  end
  car.process_way(profile, way, result, relations)
  -- A speed limit sets a way's speed in the car profile; a motorcycle in town still keeps to its class's speed.
  -- The rate routes are chosen by was worked out from the speed, so it comes down by the same share.
  local limit = SPEEDS[highway]
  if limit then
    result.forward_speed, result.forward_rate = capped(result.forward_speed, result.forward_rate, limit)
    result.backward_speed, result.backward_rate = capped(result.backward_speed, result.backward_rate, limit)
  end
end

return {
  setup = setup,
  process_way = process_way,
  process_node = car.process_node,
  process_turn = car.process_turn
}
