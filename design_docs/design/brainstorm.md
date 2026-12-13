dome-of-the-rock (dort)
=============

dort is suite of daemons and tools for keeping appropriate data fresh for consumers. 

tools
======

# monitor endpoint
should monitor an endpoint for any changes. changes in the file, or changes in a symlink chain should all trigger a change.


dort-public-ip
==========

{root}/cache/public-ip # contains a json file {"ipv4" : ...ipv4 ..., "ipv6" : ...., age : timestamp of last refresh} 

{root}/std/public-ip  # symlink to {root}/cache/public-ip 

command:
    dort-public-ip refresh
    
    refresh the data in {root}/cache/public-ip

daemon:
    dort-public-ip daemon --refresh-cadence {refresh cadence in minutes}

    a daemon that runs periodically with the provided refresh cadence (choose a sane default if not provided). can also provide settings toml file.


dort-location
==========

devise a schema for location data. use pydantic.

{root}/cache/location/public-ip/{ip} 
a json file {"lat" : ...., "lon" : ..., age : timestamp of last refresh} and all other relevant info including timezone

{root}/cache/location/manual/{name} 
a json file {"lat" : ...., "lon" : ..., age : timestamp of last refresh} and all other relevant info including timezone

{root}/std/location-ip  # symlink to {root}/cache/location/public-ip/{current_public_ip} 
{root}/std/location  # defaults to symlink {root}/std/location-ip

command:
    dort-location refresh {optional-ip}

    (use {root}/std/location-ip data if no ip is provided.)
    
    refresh the data in {root}/cache/location/public-ip-location/{ip}
    repoint {root}/std/location-ip symlink to {root}/cache/location/public-ip/{ip}

    * 

    dort-location grab county/city
    
    manually get location data from fuzzy city name, lat, lon, etc. 
    
    update in
    {root}/cache/location/manual/{country}/{city} 

    *

    dort-location set {name} 

    repoint {root}/std/location to either the ip location or the named country/city.
    

daemon:
    dort-location daemon 

    a daemon that monitors the public ip. 
    and runs dort-location refresh when the public ip changes.


dort-weather
==========

devise a schema for weather data. use pydantic.

{root}/std/weather  # default to symlink to {root}/cache/weather/{lat}/{lon} with lat,lon from {root}/std/location 


{root}/cache/weather/{lat}/{lon}/current/temp
{root}/cache/weather/{lat}/{lon}/current/cloud
{root}/cache/weather/{lat}/{lon}/current/rain
{root}/cache/weather/{lat}/{lon}/current/condition_code # standard code for determining icons


{root}/cache/weather/{lat}/{lon}/forecast/temp
{root}/cache/weather/{lat}/{lon}/forecast/cloud
{root}/cache/weather/{lat}/{lon}/forecast/rain

{root}/cache/weather/{lat}/{lon}/history/temp
{root}/cache/weather/{lat}/{lon}/history/cloud
{root}/cache/weather/{lat}/{lon}/history/rain

add other relevant data too

command:
    dort-weather refresh {optional-lat/lon} --ip {ip} --named {country/city}

    use {root}/std/location  lat/lon by default if no data provided
    use location determined from the ip if provided
    use location named location 

    
daemon:
    dort-weather daemon  {refresh cadence in minutes}

    monitors {root}/std/location for changes

    calls refresh at provided cadence. should be able to provide config.toml.







