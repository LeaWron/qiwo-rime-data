return function(env)
    local delimiter = env.engine.schema.config:get_string("inline_en/delimiter")
    if delimiter and #delimiter == 1 and delimiter:match("%p") then return delimiter end
    return "`"
end
