#!/bin/bash
# Script to run the EDA flow

echo "Running the EDA flow..."

# Check if a configuration file is provided
if [ -z "$1" ]; then
  echo "Error: No configuration file provided. Usage: $0 <config.yaml>"
  exit 1
fi

CONFIG_FILE=$1

# Validate the configuration file
if [ ! -f "$CONFIG_FILE" ]; then
  echo "Error: Configuration file '$CONFIG_FILE' does not exist."
  exit 1
fi

# Extract the project name and technology from the YAML file
PROJECT_NAME=$(grep -E '^project_name:' "$CONFIG_FILE" | awk '{print $2}')
TECHNOLOGY=$(grep -E '^technology:' "$CONFIG_FILE" | awk '{print $2}')

if [ -z "$PROJECT_NAME" ]; then
  echo "Error: 'project_name' not found in the configuration file."
  exit 1
fi

if [ -z "$TECHNOLOGY" ]; then
  echo "Error: 'technology' not found in the configuration file."
  exit 1
fi

# Validate flow steps structure:
# flow_steps:
#   - step: <name>
#     tool: <tool_name>
#     version: <tool_version>
if ! grep -qE '^flow_steps:' "$CONFIG_FILE"; then
  echo "Error: 'flow_steps' not found in the configuration file."
  exit 1
fi

FLOW_VALIDATION=$(
awk '
BEGIN {
  in_flow=0
  step_count=0
  current_step=""
  has_tool=0
  has_version=0
  missing=0
}

function finalize_step() {
  if (current_step != "") {
    if (!has_tool || !has_version) {
      missing++
      if (!has_tool) {
        print "Error: step \"" current_step "\" is missing required field: tool"
      }
      if (!has_version) {
        print "Error: step \"" current_step "\" is missing required field: version"
      }
    }
  }
}

/^flow_steps:[[:space:]]*$/ {
  in_flow=1
  next
}

in_flow && /^[^[:space:]-]/ {
  finalize_step()
  in_flow=0
  next
}

in_flow && /^[[:space:]]*-[[:space:]]*step:[[:space:]]*/ {
  finalize_step()
  step_count++
  current_step=$0
  sub(/^[[:space:]]*-[[:space:]]*step:[[:space:]]*/, "", current_step)
  has_tool=0
  has_version=0
  next
}

in_flow && current_step != "" && /^[[:space:]]*tool:[[:space:]]*/ {
  has_tool=1
  next
}

in_flow && current_step != "" && /^[[:space:]]*version:[[:space:]]*/ {
  has_version=1
  next
}

END {
  if (in_flow) {
    finalize_step()
  }
  if (step_count == 0) {
    print "Error: 'flow_steps' must contain at least one step."
    exit 2
  }
  if (missing > 0) {
    exit 3
  }
  print "OK " step_count
}
' "$CONFIG_FILE"
)

FLOW_STATUS=$?
if [ $FLOW_STATUS -ne 0 ]; then
  echo "$FLOW_VALIDATION"
  exit 1
fi

FLOW_STEP_COUNT=$(echo "$FLOW_VALIDATION" | awk '/^OK / {print $2}')
echo "Validated flow steps: $FLOW_STEP_COUNT"

# Generate a unique directory name based on date and time
TIMESTAMP=$(date +"%Y%m%d_%H%M%S")
RUN_DIR="runs/$PROJECT_NAME/$TECHNOLOGY/$TIMESTAMP"

# Create the run directory
mkdir -p "$RUN_DIR"
echo "Run directory created: $(realpath "$RUN_DIR")"

# Add your flow execution commands here
