-- Turns on the videobridge's own transcription stream for the rooms of this server, and tells the receiver which name
-- belongs to which participant: the bridge sends sound under an id only.
--
-- Enable it on the main MUC component, after "muc_meeting_id". Options:
--   vexa_transcription_url     "wss://<gateway>/jitsi-bridge/<server id>"
--   vexa_transcription_secret  the secret whose SHA-256 the receiver holds
--   vexa_transcription_rooms   a set of room names; left out, every room of the server
--
-- The people in a room see no participant for this. Telling them is the operator's duty.

local jid = require "util.jid";
local json = require "util.json";
local websocket = require "net.websocket";
local util = module:require "util";

local url = module:get_option_string("vexa_transcription_url");
local secret = module:get_option_string("vexa_transcription_secret");
local only_rooms = module:get_option_set("vexa_transcription_rooms");
local NICK = "http://jabber.org/protocol/nick";
local RETRY_SECONDS = 30;

if not url or not secret then
    module:log("error", "vexa_transcription_url and vexa_transcription_secret are needed; nothing is sent");
    return;
end

-- room JID -> { socket, ready, sent = { [endpoint id] = name } }
local links = {};

local function transcribed(room)
    return not util.is_healthcheck_room(room.jid)
        and (not only_rooms or only_rooms:contains((jid.split(room.jid))));
end

local function send_name(link, occupant)
    if not link or not link.ready or util.is_focus(occupant.nick) then return; end
    local presence = occupant:get_presence();
    local name = presence and presence:get_child_text("nick", NICK) or "";
    local endpoint = jid.resource(occupant.nick);
    if link.sent[endpoint] == name then return; end
    link.sent[endpoint] = name;
    link.socket:send(json.encode({
        event = "participant", participant = { endpointId = endpoint, name = name };
    }));
end

local function percent_encoded(text)
    return (text:gsub("[^%w%-_%.~]", function (c) return ("%%%02X"):format(c:byte()); end));
end

-- Until the receiver answers "ready" it is told nothing: it does so only for a room somebody asked it for.
local function connect(room)
    local link = { ready = false; sent = {} };
    links[room.jid] = link;
    local function again()
        if links[room.jid] ~= link then return; end
        link.ready = false;
        module:add_timer(RETRY_SECONDS, function ()
            if links[room.jid] == link then connect(room); end
        end);
    end
    link.socket = websocket.connect(url .. "/names?room=" .. percent_encoded((jid.split(room.jid))), {
        headers = { ["Authorization"] = "Bearer " .. secret };
    }, {
        onmessage = function (_, data)
            -- The room ended while this socket was still opening.
            if links[room.jid] ~= link then link.socket:close(1000); return; end
            local message = json.decode(data);
            if type(message) ~= "table" or message.event ~= "ready" then return; end
            link.ready = true;
            for _, occupant in room:each_occupant() do send_name(link, occupant); end
        end;
        onclose = again;
        onerror = again;
    });
end

-- mod_room_metadata_component makes the metadata at priority -1.
module:hook("muc-room-created", function (event)
    local room = event.room;
    if not transcribed(room) then return; end
    room.jitsiMetadata = room.jitsiMetadata or {};
    local metadata = room.jitsiMetadata;
    metadata.asyncTranscription = true;
    metadata.recording = metadata.recording or {};
    metadata.recording.isTranscribingEnabled = true;
    -- Jicofo puts these on the bridge's address: its own {{MEETING_ID}} is a random id, not the room's name.
    metadata.transcription = metadata.transcription or {};
    metadata.transcription.urlParams = metadata.transcription.urlParams or {};
    metadata.transcription.urlParams.room = (jid.split(room.jid));
    connect(room);
end, -2);

module:hook("muc-occupant-joined", function (event) send_name(links[event.room.jid], event.occupant); end, -2);
module:hook("muc-broadcast-presence", function (event) send_name(links[event.room.jid], event.occupant); end, -2);

module:hook("muc-room-destroyed", function (event)
    local link = links[event.room.jid];
    links[event.room.jid] = nil;
    if link and link.ready then link.socket:close(1000); end
end);
