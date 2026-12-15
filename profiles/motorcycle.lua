-- Motorcycle profile: the stock car profile with a motorcycle's access tags, size and limits.
--
-- Written for delivery motorcycles, which are small and mostly 125 cc or less. Many countries keep those off
-- motorways and motorroads (South Korea all motorcycles, Japan and much of Europe the small ones), so this
-- profile does too unless a way allows motorcycles explicitly.
--
-- The build copies this file next to the stock profiles, so `require('car')` loads the car profile of the
-- pinned OSRM version, and only what differs is set here.

local car = require('car')

local ALLOWED = Set {'yes', 'designated', 'permissive'}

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

  -- Turning and turning back cost a motorcycle less time than a car.
  profile.properties.u_turn_penalty = 10
  profile.turn_penalty = 5

  return profile
end

local function motorcycle_tag_allows(way)
  return ALLOWED[way:get_value_by_key('motorcycle')] or ALLOWED[way:get_value_by_key('motor_vehicle')]
end

function process_way(profile, way, result, relations)
  local highway = way:get_value_by_key('highway')
  local motorroad = way:get_value_by_key('motorroad')
  if (highway == 'motorway' or highway == 'motorway_link' or motorroad == 'yes') and not motorcycle_tag_allows(way) then
    return
  end
  car.process_way(profile, way, result, relations)
end

return {
  setup = setup,
  process_way = process_way,
  process_node = car.process_node,
  process_turn = car.process_turn
}
