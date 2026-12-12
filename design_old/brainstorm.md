dome of the rock is an application for controlling all aspects of a desktop environment with and "everything is a file" philosophy.

{root} folder should be specifiable.

data accessed through a folder with symlinks to where the data is (if a std link is unavailable a sane fallback should be used).
{root}/std/...

commands should be sent to daemon via a cli (using typer library).

events should be published to an event bus on a unix socket. all events should be in single line json format.

standard endpoints
================
these are the endpoints where data should be read from

{root}/std/location # default link to ip location {root}/data/location/ip
{root}/std/timezone # default link to {root}/data/timezone/std/utc
{root}/std/weather  # default link to {root}/data/weather/by_name/std 



location plugin
=======
keep the following data up to date.   

json format:
{"lat" : ..., "lon" : ...}

{root}/data/location/ip        # default. updated periodically and/or when the ip changes 
{root}/data/location/system    # location specified by the root system


{root}/data/location/{name}    # location specified by user or kept up to date by 3rd party daemon

event to the event bus if one of these locations change. 
separate event to 

timezone plugin
=======
monitor the eventbus for changes. update the timezones if locations changed

{root}/data/timezone/std/utc       # default. appropriate json format. timezone (e,g. UTC+2). keeping daylight savings in to account for the location at given by ~/.config/domeoftherock/std/location
{root}/data/timezone/system/utc    # keeping daylight savings in to account for the system location 
{root}/data/timezone/ip/utc    # keeping daylight savings in to account for the ip location 


weather
=========
monitor the eventbus for changes. update the timezones if locations changed

{root}/data/weather/monitor  # list of location to keep updated default {"name" :"std", "path", "{root}/std/location"}

{root}/data/weather/by_name/{name}   # symlink to {root}/data/weather/by_lat_lon/{lat}/{lon}

{root}/data/weather/by_lat_lon/{lat}/{lon}/forecast/temp   # list of forecast temperatures at future times (appropriate list of json records)
{root}/data/weather/by_lat_lon/{lat}/{lon}/forecast/cloud  # list of forecast cloud cover at future times (appropriate list of json records)
{root}/data/weather/by_lat_lon/{lat}/{lon}/forecast/rain   # list of forecast rain at future times (appropriate list of json records)

{root}/data/weather/by_lat_lon/{lat}/{lon}/history/temp    
{root}/data/weather/by_lat_lon/{lat}/{lon}/history/cloud 
{root}/data/weather/by_lat_lon/{lat}/{lon}/history/rain 

{root}/data/weather/by_lat_lon/{lat}/{lon}/current/temp    # single record of current temp  
{root}/data/weather/by_lat_lon/{lat}/{lon}/current/cloud   # single record of current cloud cover
{root}/data/weather/by_lat_lon/{lat}/{lon}/current/rain    # single record of current rain



what other data is relevant?
